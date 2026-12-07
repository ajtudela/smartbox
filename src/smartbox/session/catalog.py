"""Neutral discovery catalog and the NodeFacts projection.

The catalog owns topology and discovery snapshots. The engine owns live slots;
:meth:`DeviceCatalog.facts` applies the single discovery/live precedence rule
so adapters and replay do not assemble facts by hand.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from smartbox.core.state import NodeState, node_device_id, node_key as core_node_key
from smartbox.device.capabilities import NodeFacts
from smartbox.device.codes import product_code
from smartbox.protocol.client import NodeRef
from smartbox.protocol.reseller import SmartboxReseller

__all__ = [
    "CatalogChanged",
    "CatalogDiff",
    "DeviceCatalog",
    "DeviceEntry",
    "NodeEntry",
    "NodeTarget",
    "as_node_key",
    "as_node_ref",
]

#: A node address accepted across session reads and writes (``NodeRef`` or ``"type/addr"``).
NodeTarget = NodeRef | str


def as_node_key(node: NodeTarget) -> str:
    """Return the canonical ``type/addr`` key for a node reference or key."""
    if isinstance(node, NodeRef):
        return core_node_key(node.node_type, node.addr)
    return node


def as_node_ref(node: NodeTarget) -> NodeRef:
    """Return a :class:`NodeRef` for a node reference or ``type/addr`` key."""
    if isinstance(node, NodeRef):
        return node
    node_type, sep, addr = node.partition("/")
    if not node_type or not sep or not addr or "/" in addr:
        msg = f"malformed node address: {node!r}"
        raise ValueError(msg)
    return NodeRef(node_type, addr)


@dataclass(frozen=True, slots=True)
class DeviceEntry:
    """One box: registry identity and device-level discovery facts."""

    dev_id: str
    home_id: str | None
    name: str
    model_id: str | None
    sw_version: str | None
    serial_number: str | None
    reseller: SmartboxReseller | None = None
    box_power_limit_available: bool = True


@dataclass(frozen=True, slots=True)
class NodeEntry:
    """One node: identity plus its discovery snapshot."""

    dev_id: str
    node_type: str
    addr: int
    name: str | None
    version: Mapping[str, str] = field(default_factory=dict)
    setup: Mapping[str, Any] = field(default_factory=dict)
    status: Mapping[str, Any] = field(default_factory=dict)

    @property
    def node_key(self) -> str:
        """The engine/stream key for this node."""
        return core_node_key(self.node_type, self.addr)

    @property
    def node_id(self) -> str:
        """Stable registry id used by adapters."""
        return node_device_id(self.dev_id, self.node_key)

    @property
    def pid(self) -> str | None:
        """Discovery product id."""
        value = self.version.get("pid")
        return value if isinstance(value, str) and value else None

    @property
    def hw_version(self) -> str | None:
        """Discovery hardware version."""
        value = self.version.get("hw_version")
        return value if isinstance(value, str) and value else None

    @property
    def fw_version(self) -> str | None:
        """Discovery firmware version."""
        value = self.version.get("fw_version")
        return value if isinstance(value, str) and value else None

    @property
    def model_code(self) -> str | None:
        """The vendor's product model code (PID characters 3-4)."""
        return product_code(self.pid)


@dataclass(frozen=True, slots=True)
class CatalogDiff:
    """What changed between two catalog snapshots.

    ``devices_removed`` carries ids; removed nodes are ``(dev_id, node_key)``
    pairs.
    """

    devices_added: tuple[DeviceEntry, ...] = ()
    devices_removed: tuple[str, ...] = ()
    nodes_added: tuple[NodeEntry, ...] = ()
    nodes_removed: tuple[tuple[str, str], ...] = ()

    @property
    def empty(self) -> bool:
        """Whether the diff changes nothing."""
        return not (
            self.devices_added
            or self.devices_removed
            or self.nodes_added
            or self.nodes_removed
        )


@dataclass(frozen=True, slots=True)
class CatalogChanged:
    """The catalog moved; adapters reconcile devices and entities from it.

    ``complete`` is the installed catalog's completeness. A removal in a
    ``complete=False`` event is not evidence of an account removal; consumers
    must defer destructive reconciliation until a complete read arrives.
    """

    diff: CatalogDiff
    complete: bool = True


@dataclass(frozen=True)
class DeviceCatalog:
    """The neutral installed topology for one account/session.

    ``complete`` is False when discovery skipped an unreadable home or dev
    entry, so at least one part of the account is missing from this snapshot.
    Consumers that remove devices, nodes or entities must treat the absence of
    an entry in an incomplete catalog as unknown.
    """

    devices: tuple[DeviceEntry, ...] = ()
    nodes: tuple[NodeEntry, ...] = ()
    complete: bool = True

    _devices: Mapping[str, DeviceEntry] = field(
        init=False, repr=False, compare=False, default_factory=dict
    )
    _nodes: Mapping[tuple[str, str], NodeEntry] = field(
        init=False, repr=False, compare=False, default_factory=dict
    )

    def __post_init__(self) -> None:
        """Build the lookup indexes once."""
        object.__setattr__(
            self, "_devices", {device.dev_id: device for device in self.devices}
        )
        object.__setattr__(
            self,
            "_nodes",
            {(node.dev_id, node.node_key): node for node in self.nodes},
        )

    def device(self, dev_id: str) -> DeviceEntry | None:
        """Return one box, or None."""
        return self._devices.get(dev_id)

    def node(self, dev_id: str, node: NodeTarget) -> NodeEntry | None:
        """Return one node by device and ``NodeRef`` or ``type/addr`` key."""
        return self._nodes.get((dev_id, as_node_key(node)))

    def diff(self, other: DeviceCatalog) -> CatalogDiff:
        """Return the devices and nodes needed to turn this snapshot into ``other``."""
        return CatalogDiff(
            devices_added=tuple(
                other._devices[key]
                for key in sorted(other._devices.keys() - self._devices)
            ),
            devices_removed=tuple(sorted(self._devices.keys() - other._devices)),
            nodes_added=tuple(
                other._nodes[key] for key in sorted(other._nodes.keys() - self._nodes)
            ),
            nodes_removed=tuple(sorted(self._nodes.keys() - other._nodes)),
        )

    def with_device(self, device: DeviceEntry) -> DeviceCatalog:
        """Return a copy with one box added or replaced."""
        devices = [item for item in self.devices if item.dev_id != device.dev_id]
        devices.append(device)
        return self._replace(devices=tuple(devices))

    def without_device(self, dev_id: str) -> DeviceCatalog:
        """Return a copy without one box and every node it owns."""
        return self._replace(
            devices=tuple(device for device in self.devices if device.dev_id != dev_id),
            nodes=tuple(node for node in self.nodes if node.dev_id != dev_id),
        )

    def with_node(self, node: NodeEntry) -> DeviceCatalog:
        """Return a copy with one node added or replaced."""
        nodes = [
            item
            for item in self.nodes
            if (item.dev_id, item.node_key) != (node.dev_id, node.node_key)
        ]
        nodes.append(node)
        return self._replace(nodes=tuple(nodes))

    def without_node(self, dev_id: str, node: NodeTarget) -> DeviceCatalog:
        """Return a copy without one node."""
        target = as_node_key(node)
        return self._replace(
            nodes=tuple(
                entry
                for entry in self.nodes
                if (entry.dev_id, entry.node_key) != (dev_id, target)
            )
        )

    def _replace(
        self,
        *,
        devices: tuple[DeviceEntry, ...] | None = None,
        nodes: tuple[NodeEntry, ...] | None = None,
    ) -> DeviceCatalog:
        """Build a copy with the given collections replaced."""
        return DeviceCatalog(
            devices=self.devices if devices is None else devices,
            nodes=self.nodes if nodes is None else nodes,
            complete=self.complete,
        )

    def facts(
        self,
        dev_id: str,
        node: NodeTarget,
        state: NodeState | None = None,
    ) -> NodeFacts:
        """Project catalog identity and live slots into the policy input.

        The per-slot precedence rule lives on :meth:`NodeFacts.with_state`, so
        every consumer gets the same answer: a non-empty live slot wins and an
        empty one keeps discovery.
        """
        key = as_node_key(node)
        entry = self.node(dev_id, key)
        if entry is None:
            msg = f"node {dev_id}/{key} is not in the catalog"
            raise KeyError(msg)
        device = self.device(dev_id)
        if device is None:
            msg = f"device {dev_id} is not in the catalog"
            raise KeyError(msg)

        facts = NodeFacts(
            entry.node_type,
            entry.pid,
            entry.fw_version,
            entry.setup,
            status=entry.status,
            brand_name=device.reseller.name if device.reseller is not None else None,
            box_power_limit_available=device.box_power_limit_available,
        )
        return facts.with_state(state)
