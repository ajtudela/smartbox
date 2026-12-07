"""Neutral discovery reads: the catalog and account membership.

The session owns discovery. This module performs the REST reads and validates
their shape; it knows no Home Assistant types, repair issues or config
entries. Protocol errors propagate raw so the caller can map them to its own
lifecycle (retry, reauth, reload).

The wire rules and their provenance live in the integration's
``docs/api-contract.md``; only the neutral mechanics are here.
"""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine, Mapping
from dataclasses import dataclass
import logging
from typing import Any, Protocol, cast

from smartbox.core import (
    is_empty_slot,
    node_device_id,
    normalize_node_addr,
    valid_power_limit,
)
from smartbox.protocol.client import NodeRef
from smartbox.protocol.errors import AuthError, SmartboxError, TransportUnavailableError
from smartbox.protocol.reseller import SmartboxReseller
from smartbox.protocol.values import bounded_repr

from .catalog import DeviceCatalog, DeviceEntry, NodeEntry

__all__ = [
    "MembershipSnapshot",
    "discover_catalog",
    "discover_membership",
]

_LOGGER = logging.getLogger(__name__)

#: Bound one full discovery pass. The client already bounds each REST call;
#: this keeps a slow account from stretching setup across every device.
DISCOVERY_TIMEOUT = 120.0

#: The API's wire node-type enum. Product/UI categories from the per-tenant
#: capabilities payload are not wire types (docs/api-ws-user.md §2.5).
WIRE_NODE_TYPES: frozenset[str] = frozenset({"htr", "thm", "htr_mod", "acm", "pmo"})

_PMO = "pmo"


class DiscoveryClient(Protocol):
    """The REST reads discovery needs (the protocol client satisfies it)."""

    async def get_grouped_devices(self) -> object: ...

    async def get_nodes(self, dev_id: str) -> object: ...

    async def get_power_limit(self, dev_id: str) -> object: ...

    async def get_dev_data(self, dev_id: str) -> object: ...

    async def get_node_status(self, dev_id: str, node: NodeRef) -> object: ...

    async def get_node_setup(self, dev_id: str, node: NodeRef) -> object: ...

    async def get_node_version(self, dev_id: str, node: NodeRef) -> object: ...


@dataclass(frozen=True)
class MembershipSnapshot:
    """A fully parsed account membership read used for removal confirmation.

    ``unconfirmed_dev_ids`` names the boxes whose node list was not fully
    parsed; a node of such a box is never removed on the strength of this
    read. ``raw_nodes`` keeps each box's node list so a contradicted shrink
    can be replayed into the engine; ``node_keys`` maps a registry node id
    back to its canonical ``type/addr`` key and ``node_devs`` to its box.
    """

    dev_ids: frozenset[str]
    node_ids: frozenset[str]
    unconfirmed_dev_ids: frozenset[str]
    raw_nodes: Mapping[str, tuple[Any, ...]]
    node_keys: Mapping[str, str]
    node_devs: Mapping[str, str]


def _bounded_keys(entry: Mapping[str, Any]) -> str:
    """Return a bounded repr of an entry's key names."""
    return bounded_repr(sorted(entry))


def _htr_system_has_power_limit(htr_system: Mapping[str, Any]) -> bool:
    """Whether a snapshot's ``htr_system`` subtree configures a box power limit.

    A boxless parent still serves ``{"power_limit": {}}`` here, so a non-empty
    subtree is not evidence of a box. Both copies the server keeps in step
    count: the object value and ``setup.power_limit``, the latter staying ``0``
    for a box whose limit was cleared.
    """
    limit = htr_system.get("power_limit")
    if isinstance(limit, Mapping):
        limit = limit.get("power_limit")
    if valid_power_limit(limit) is not None:
        return True
    if limit is not None and limit not in ("", {}):
        # Present but unreadable: a drifted copy on a real box, not the boxless
        # placeholder. Keep the surface rather than trusting garbage.
        return True
    setup = htr_system.get("setup")
    fallback = setup.get("power_limit") if isinstance(setup, Mapping) else None
    return valid_power_limit(fallback) is not None


async def _confirm_boxless(client: DiscoveryClient, dev_id: str) -> bool:
    """Confirm a rejected power-limit probe with a snapshot-shaped dev_data."""
    try:
        dev_data = await client.get_dev_data(dev_id)
    except (SmartboxError, OSError):  # fmt: skip
        return False
    if not isinstance(dev_data, Mapping):
        return False
    if not isinstance(dev_data.get("nodes"), list) or not isinstance(
        dev_data.get("away_status"), Mapping
    ):
        return False
    htr_system = dev_data.get("htr_system")
    if htr_system is None:
        return True
    if not isinstance(htr_system, Mapping):
        return False
    return not _htr_system_has_power_limit(htr_system)


async def _box_power_limit_available(client: DiscoveryClient, dev_id: str) -> bool:
    """Probe the box power limit, confirming absence against the snapshot."""
    try:
        payload = await client.get_power_limit(dev_id)
    except (AuthError, TransportUnavailableError) as ex:
        # A transport or auth failure says nothing about the capability.
        _LOGGER.debug(
            "Could not probe box power limit for %r (%s); keeping it",
            dev_id,
            type(ex).__name__,
        )
        return True
    except SmartboxError as ex:
        # A SmartboxError can be a 403 or a malformed 2xx body. Only a
        # snapshot-shaped dev_data without htr_system confirms absence.
        if await _confirm_boxless(client, dev_id):
            _LOGGER.debug(
                "Box power limit unavailable for %r (%s)", dev_id, type(ex).__name__
            )
            return False
        return True
    if isinstance(payload, Mapping):
        value = payload.get("power_limit")
        if isinstance(value, (str, int, float)) and str(value).strip():
            return True
    if await _confirm_boxless(client, dev_id):
        _LOGGER.debug("Box power limit returned no value for %r", dev_id)
        return False
    return True


def _readable_node_entries(
    entries: list[Any], dev_id: str
) -> tuple[list[Mapping[str, Any]], bool]:
    """Keep one box's installed, well-formed ``mgr/nodes`` entries.

    Empty slots (``installed: false``) are not nodes and are not read; skipping
    them does not make discovery incomplete. A malformed entry does make it
    incomplete: removal reconciliation must not infer absence from a list it
    could not fully parse.
    """
    complete = True
    readable: list[Mapping[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, Mapping):
            complete = False
            continue
        if is_empty_slot(entry):
            continue
        try:
            _node_ref_from_info(entry)
        except SmartboxError as ex:
            complete = False
            _LOGGER.warning("Skipping malformed node on %r: %s", dev_id, ex)
            continue
        readable.append(entry)
    return readable, complete


def _node_ref_from_info(node_info: Mapping[str, Any]) -> NodeRef:
    """Validate one ``mgr/nodes`` entry into a node reference."""
    node_type = node_info.get("type")
    if not isinstance(node_type, str) or not node_type:
        msg = f"Node entry missing type (keys={_bounded_keys(node_info)})"
        raise SmartboxError(msg)
    addr = normalize_node_addr(node_info.get("addr"))
    if addr is None:
        msg = f"Node entry missing/invalid addr (keys={_bounded_keys(node_info)})"
        raise SmartboxError(msg)
    return NodeRef(node_type, str(addr))


async def _gather_reads[T](*coros: Coroutine[Any, Any, T]) -> list[T]:
    """Run the per-node reads together, cancelling siblings on failure."""
    tasks = [asyncio.ensure_future(coro) for coro in coros]
    try:
        return list(await asyncio.gather(*tasks))
    except BaseException:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise


def _require_object(
    payload: object,
    slot: str,
    dev_id: str,
    ref: NodeRef,
) -> Mapping[str, Any]:
    """Validate one successful node read is a JSON object (fail closed)."""
    if not isinstance(payload, Mapping):
        msg = (
            f"{slot} payload for {dev_id}/{ref.node_type}/{ref.addr} "
            f"is not an object (type={type(payload).__name__})"
        )
        raise SmartboxError(msg)
    return payload


async def _read_node(
    client: DiscoveryClient, dev_id: str, node_info: Mapping[str, Any]
) -> NodeEntry:
    """Read one node's setup/status/version (one round-trip window)."""
    ref = _node_ref_from_info(node_info)
    if ref.node_type not in WIRE_NODE_TYPES:
        # Do not probe an unsupported wire type: its status/setup/version
        # paths may not exist, and one bad node must not fail the whole entry.
        _LOGGER.warning(
            "Skipping node %r on %r: wire node type %r is not one of %s "
            "(product categories in client-data capabilities are not wire types)",
            node_info.get("name") or ref.addr,
            dev_id,
            ref.node_type,
            sorted(WIRE_NODE_TYPES),
        )
        return NodeEntry(
            dev_id=dev_id,
            node_type=ref.node_type,
            addr=int(ref.addr),
            name=_node_name(node_info),
        )
    if ref.node_type == _PMO:
        # PMO nodes carry no status gate; the engine store owns their state.
        status_payload: object = {}
        setup, version = await _gather_reads(
            client.get_node_setup(dev_id, ref),
            client.get_node_version(dev_id, ref),
        )
    else:
        status_payload, setup, version = await _gather_reads(
            client.get_node_status(dev_id, ref),
            client.get_node_setup(dev_id, ref),
            client.get_node_version(dev_id, ref),
        )
    return NodeEntry(
        dev_id=dev_id,
        node_type=ref.node_type,
        addr=int(ref.addr),
        name=_node_name(node_info),
        version=cast(
            "Mapping[str, str]", dict(_require_object(version, "version", dev_id, ref))
        ),
        setup=_require_object(setup, "setup", dev_id, ref),
        status=_require_object(status_payload, "status", dev_id, ref),
    )


def _node_name(node_info: Mapping[str, Any]) -> str | None:
    """Return the node's wire name when it is a string."""
    name = node_info.get("name")
    return name if isinstance(name, str) and name else None


def _device_entry(
    dev: Mapping[str, Any], home_id: str | None, reseller: SmartboxReseller | None
) -> DeviceEntry:
    """Validate one home devs entry into box identity (SmartboxError on drift)."""
    dev_id = dev.get("dev_id")
    if not isinstance(dev_id, str) or not dev_id:
        msg = (
            f"Device entry missing dev_id "
            f"(type={type(dev).__name__}, keys={_bounded_keys(dev)})"
        )
        raise SmartboxError(msg)
    model_id = dev.get("product_id")
    sw_version = dev.get("fw_version")
    serial_number = dev.get("serial_id")
    name = dev.get("name")
    return DeviceEntry(
        dev_id=dev_id,
        home_id=home_id,
        name=name if isinstance(name, str) and name else dev_id,
        model_id=str(model_id) if model_id is not None else None,
        sw_version=str(sw_version) if sw_version is not None else None,
        serial_number=str(serial_number) if serial_number is not None else None,
        reseller=reseller,
    )


async def discover_catalog(
    client: DiscoveryClient, reseller: SmartboxReseller | None = None
) -> DeviceCatalog:
    """Discover boxes and nodes with a bounded overall pass."""
    try:
        async with asyncio.timeout(DISCOVERY_TIMEOUT):
            return await _discover_catalog(client, reseller)
    except TimeoutError as err:
        msg = f"Smartbox discovery timed out after {DISCOVERY_TIMEOUT:g}s"
        raise TransportUnavailableError(msg) from err


async def _discover_catalog(
    client: DiscoveryClient, reseller: SmartboxReseller | None = None
) -> DeviceCatalog:
    """Discover boxes and nodes with plain REST reads over the client.

    Reads grouped_devs (homes + devs), then per device mgr/nodes and per node
    setup/status/version - the per-node reads of one device run together, and
    the optional box power-limit probe shares a window with the device's nodes
    read. Protocol-layer errors propagate RAW for the caller to map: a
    half-discovered session must never load; the optional capability probe is
    the one exception and keeps the surface on transport or auth failure.
    """
    homes = await client.get_grouped_devices()
    if not isinstance(homes, list):
        msg = (
            f"Unexpected grouped-devices payload "
            f"(type={type(homes).__name__}, "
            f"length={len(homes) if hasattr(homes, '__len__') else 'n/a'})"
        )
        raise SmartboxError(msg)
    devices: list[DeviceEntry] = []
    nodes: list[NodeEntry] = []
    complete = True
    for home in homes:
        if not isinstance(home, Mapping) or "id" not in home:
            _LOGGER.warning(
                "Discovery skipped a malformed home entry: %s", bounded_repr(home)
            )
            complete = False
            continue
        home_id = home["id"]
        if "devs" not in home:
            # A missing list is a malformed home, not an empty one: treating
            # it as empty would make every box in that home look removed.
            _LOGGER.warning(
                "Discovery skipped home %r: no devs list (keys=%s)",
                home_id,
                bounded_repr(sorted(home)),
            )
            complete = False
            continue
        devs = home["devs"]
        if not isinstance(devs, list):
            msg = f"Home entry has an ill-typed devs list (type={type(devs).__name__})"
            raise SmartboxError(msg)
        # Boxes are read one at a time: the vendor account has per-account
        # request limits, and the overall deadline bounds a slow pass.
        for dev in devs:
            if not isinstance(dev, Mapping):
                _LOGGER.warning(
                    "Discovery skipped a malformed dev entry in home %r: %s",
                    home_id,
                    bounded_repr(dev),
                )
                complete = False
                continue
            device = _device_entry(
                dev, home_id if isinstance(home_id, str) else None, reseller
            )
            reads = [
                asyncio.create_task(_box_power_limit_available(client, device.dev_id)),
                asyncio.create_task(client.get_nodes(device.dev_id)),
            ]
            try:
                available, node_payload = await asyncio.gather(*reads)
            except BaseException:
                for read in reads:
                    read.cancel()
                await asyncio.gather(*reads, return_exceptions=True)
                raise
            if not available:
                device = DeviceEntry(
                    dev_id=device.dev_id,
                    home_id=device.home_id,
                    name=device.name,
                    model_id=device.model_id,
                    sw_version=device.sw_version,
                    serial_number=device.serial_number,
                    reseller=device.reseller,
                    box_power_limit_available=False,
                )
            devices.append(device)
            entries, entries_complete = _readable_node_entries(
                cast("list[Any]", node_payload), device.dev_id
            )
            complete = complete and entries_complete
            nodes.extend(
                await _gather_reads(
                    *(_read_node(client, device.dev_id, entry) for entry in entries)
                )
            )
    # An empty payload is not evidence of an empty account: the engine
    # refuses the same shape, and treating it as complete would make a
    # truncated or rolled-back response sweep every stored device. Keep the
    # catalog incomplete until at least one box was parsed.
    if not devices:
        complete = False
    return DeviceCatalog(
        devices=tuple(devices),
        nodes=tuple(nodes),
        complete=complete,
    )


def _membership_nodes(
    dev_id: str,
    entries: list[Any],
    node_ids: set[str],
    node_keys: dict[str, str],
    node_devs: dict[str, str],
) -> bool:
    """Collect one box's parsed node ids; False when an entry was malformed."""
    confirmed = True
    for entry in entries:
        if not isinstance(entry, Mapping):
            confirmed = False
            continue
        if is_empty_slot(entry):
            # An emptied slot is absent from membership: a stale registry
            # device must not cancel its own removal confirmation.
            continue
        try:
            ref = _node_ref_from_info(entry)
        except SmartboxError:
            confirmed = False
            continue
        key = f"{ref.node_type}/{ref.addr}"
        node_id = node_device_id(dev_id, key)
        node_ids.add(node_id)
        node_keys[node_id] = key
        node_devs[node_id] = dev_id
    return confirmed


async def discover_membership(client: DiscoveryClient) -> MembershipSnapshot:
    """Read the account's boxes and their full node lists with one deadline."""
    try:
        async with asyncio.timeout(DISCOVERY_TIMEOUT):
            return await _discover_membership(client)
    except TimeoutError as err:
        msg = f"Smartbox discovery timed out after {DISCOVERY_TIMEOUT:g}s"
        raise TransportUnavailableError(msg) from err


async def _discover_membership(client: DiscoveryClient) -> MembershipSnapshot:
    """Read the account's boxes and their full node lists.

    Stricter than identity discovery on purpose: a removal confirmation must
    never infer an absence from a payload it could not parse. An unreadable
    home or dev entry raises (the caller retries); a malformed node entry
    marks its box unconfirmed while the rest of the account stays usable.
    """
    homes = await client.get_grouped_devices()
    if not isinstance(homes, list):
        msg = (
            f"Unexpected grouped-devices payload "
            f"(type={type(homes).__name__}, "
            f"length={len(homes) if hasattr(homes, '__len__') else 'n/a'})"
        )
        raise SmartboxError(msg)
    dev_ids: set[str] = set()
    node_ids: set[str] = set()
    unconfirmed: set[str] = set()
    raw_nodes: dict[str, tuple[Any, ...]] = {}
    node_keys: dict[str, str] = {}
    node_devs: dict[str, str] = {}
    for home in homes:
        if not isinstance(home, Mapping) or "id" not in home:
            msg = "Membership home entry is not a dict with an id"
            raise SmartboxError(msg)
        if "devs" not in home:
            msg = "Membership home entry has no devs list"
            raise SmartboxError(msg)
        devs = home["devs"]
        if not isinstance(devs, list):
            msg = (
                "Membership home has an ill-typed devs list "
                f"(type={type(devs).__name__})"
            )
            raise SmartboxError(msg)
        for dev in devs:
            if not isinstance(dev, Mapping):
                msg = "Membership dev entry is not a dict"
                raise SmartboxError(msg)
            dev_id = dev.get("dev_id")
            if not isinstance(dev_id, str) or not dev_id:
                msg = "Membership dev entry is missing dev_id"
                raise SmartboxError(msg)
            dev_ids.add(dev_id)
            entries = cast("list[Any]", await client.get_nodes(dev_id))
            raw_nodes[dev_id] = tuple(entries)
            if not _membership_nodes(dev_id, entries, node_ids, node_keys, node_devs):
                unconfirmed.add(dev_id)
    if not dev_ids:
        msg = "Membership read returned no devices"
        raise SmartboxError(msg)
    return MembershipSnapshot(
        dev_ids=frozenset(dev_ids),
        node_ids=frozenset(node_ids),
        unconfirmed_dev_ids=frozenset(unconfirmed),
        raw_nodes=raw_nodes,
        node_keys=node_keys,
        node_devs=node_devs,
    )
