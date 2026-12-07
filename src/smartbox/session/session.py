"""Session composition root.

The session owns the catalog, engine and (when present) client/transport. It
exposes the adapter-facing reads, the catalog/live facts projection and the
domain write boundary (:class:`SessionWrites`); the engine and transport stay
implementation details.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
import contextlib
from datetime import datetime
import logging
from typing import TYPE_CHECKING, Any, Protocol

from smartbox.core.deadlines import NodeDeadline
from smartbox.core.engine import (
    UNAVAILABLE_DELAY,
    WRITE_CONFIRM_TIMEOUT,
    SmartboxEngine,
)
from smartbox.core.feed import FeedMonitor
from smartbox.core.state import (
    Change,
    DeviceRemoved,
    DeviceState,
    NodeAdded,
    NodeRemoved,
    NodeState,
    WorldState,
)
from smartbox.device import NodeFacts, NodeView
from smartbox.protocol.auth import (
    AuthConfig,
    ManagedTokenSource,
    TokenBundle,
    TokenManager,
)
from smartbox.protocol.client import NodeRef, SmartboxClient
from smartbox.protocol.events import Update
from smartbox.protocol.reseller import SmartboxReseller
from smartbox.protocol.transport import Transport
from smartbox.protocol.ws_user import WsUserTransport

from .catalog import (
    CatalogChanged,
    CatalogDiff,
    DeviceCatalog,
    DeviceEntry,
    NodeEntry,
    NodeTarget,
    as_node_key,
    as_node_ref,
)
from .discovery import MembershipSnapshot, discover_catalog, discover_membership
from .observer import ExchangeHandler, _ObservingClient
from .writes import SessionWrites

if TYPE_CHECKING:
    from aiohttp import ClientSession

__all__ = [
    "SessionWrites",
    "SmartboxSession",
]

_LOGGER = logging.getLogger(__name__)


class CatalogChangeHandler(Protocol):
    """A subscriber that accepts engine changes and catalog diffs."""

    async def __call__(self, change: Change | CatalogChanged) -> None: ...


def ws_user_transport(
    token_source: ManagedTokenSource,
    api_host: str,
    *,
    session: ClientSession | None = None,
    on_raw_frame: Callable[[str], Awaitable[None]] | None = None,
) -> Transport:
    """Build the production websocket transport (the adapter's default)."""
    return WsUserTransport(
        token_source, api_host, session=session, on_raw_frame=on_raw_frame
    )


class SessionClient(Protocol):
    """The complete client surface a composed session calls.

    The protocol names every read and write the session delegates, so a
    narrow or mistyped client fails at the type checker instead of at a
    ``getattr`` call in production.
    """

    async def post(self, path: str, body: Mapping[str, object]) -> None: ...

    async def get_node_status(self, dev_id: str, node: NodeRef) -> dict[str, Any]: ...

    async def get_node_setup(self, dev_id: str, node: NodeRef) -> dict[str, Any]: ...

    async def get_node_prog(self, dev_id: str, node: NodeRef) -> dict[str, Any]: ...

    async def get_grouped_devices(self) -> object: ...

    async def get_nodes(self, dev_id: str) -> object: ...

    async def get_power_limit(self, dev_id: str) -> object: ...

    async def get_dev_data(self, dev_id: str) -> object: ...

    async def get_node_version(self, dev_id: str, node: NodeRef) -> object: ...

    async def get_api_version(self) -> dict[str, Any]: ...

    async def health_check(self) -> dict[str, Any]: ...

    async def get_node_power(self, dev_id: str, node: NodeRef) -> int: ...

    async def get_node_samples(
        self,
        dev_id: str,
        node: NodeRef,
        from_epoch: int,
        to_epoch: int,
    ) -> list[dict[str, Any]]: ...

    async def get_rtc_time(self, dev_id: str) -> dict[str, Any]: ...

    async def close(self) -> None: ...


class SmartboxSession:
    """One account session: catalog, engine and optional wire components.

    The catalog, engine, client and transport belong to the session. Adapters
    read through the projections, write through :attr:`writes`, and subscribe
    to one stream carrying both engine changes and catalog diffs; they do not
    receive the engine, client or transport objects.
    """

    def __init__(
        self,
        *,
        catalog: DeviceCatalog,
        engine: SmartboxEngine,
        client: SessionClient | None = None,
        transport: Transport | None = None,
        reseller: SmartboxReseller | None = None,
        auth: TokenManager | None = None,
        token_origin: str = "granted",  # noqa: S107 - an origin label
    ) -> None:
        """Compose one catalog/engine pair and its optional wire components."""
        self._catalog = catalog
        self._engine = engine
        self._client = client
        self._transport = transport
        self._reseller = reseller
        self._auth = auth
        self._token_origin = token_origin
        self._closed = False
        self._close_done = asyncio.Event()
        self._writes = SessionWrites(engine, facts_for=self.facts)
        self._refresh_lock = asyncio.Lock()
        self._subscribers: list[CatalogChangeHandler] = []
        # Internal membership projection: the catalog follows the engine's
        # authoritative add/remove evidence before adapters see the change.
        self._unsubscribe_engine = engine.subscribe(self._on_engine_change)

    @classmethod
    async def connect(
        cls,
        *,
        config: AuthConfig,
        reseller: SmartboxReseller | None = None,
        websession: ClientSession | None = None,
        on_grant: Callable[[TokenBundle], Awaitable[None]] | None = None,
        initial_tokens: TokenBundle | None = None,
        unavailable_delay: float = UNAVAILABLE_DELAY,
        write_confirm_timeout: float = WRITE_CONFIRM_TIMEOUT,
        on_raw_frame: Callable[[str], Awaitable[None]] | None = None,
        on_exchange: ExchangeHandler | None = None,
    ) -> SmartboxSession:
        """Build the client, resume or grant a token, then discover.

        The transport's own handshake is the capability check; ``connect``
        opens no probe socket, so the first ``ws_user`` connection is the one
        supervision keeps. Protocol errors propagate raw for the caller to map
        to its own lifecycle.
        """
        client = SmartboxClient(
            config,
            session=websession,
            on_grant=on_grant,
            initial_tokens=initial_tokens,
        )
        try:
            auth = client.auth
            client_session = client.session
            await auth.get_token()
            origin = (
                "restored"
                if getattr(auth, "seed_accepted", False)
                and getattr(auth, "last_grant", None) != "password"
                else "granted"
            )
            observed = (
                _ObservingClient(client, on_exchange)
                if on_exchange is not None
                else client
            )
            catalog = await discover_catalog(observed, reseller)
            transport = ws_user_transport(
                ManagedTokenSource(auth),
                config.api_host,
                session=client_session,
                on_raw_frame=on_raw_frame,
            )
            return cls(
                catalog=catalog,
                engine=SmartboxEngine(
                    observed,
                    unavailable_delay=unavailable_delay,
                    write_confirm_timeout=write_confirm_timeout,
                ),
                client=observed,
                transport=transport,
                reseller=reseller,
                auth=auth,
                token_origin=origin,
            )
        except BaseException:
            # The injected websession belongs to the caller; the client only
            # closes the session it created itself. Either way, release it
            # before propagating a failed grant/discovery.
            with contextlib.suppress(Exception):
                await client.close()
            raise

    @property
    def catalog(self) -> DeviceCatalog:
        """The neutral topology for this session."""
        return self._catalog

    @property
    def closed(self) -> bool:
        """Whether :meth:`close` released the wire components.

        Teardown and test code use this; normal reads do not depend on it.
        """
        return self._closed

    @property
    def token_origin(self) -> str:
        """How the current token was obtained: ``restored`` or ``granted``."""
        return self._token_origin

    @property
    def token_expiry(self) -> datetime | None:
        """The current access token's expiry, when the auth layer knows it."""
        return getattr(self._auth, "token_expiry", None)

    @property
    def transport_facts(self) -> dict[str, object]:
        """Diagnostics for the attached transport (empty without one)."""
        facts = getattr(self._transport, "facts", None)
        return dict(facts or {})

    @property
    def writes(self) -> SessionWrites:
        """The adapter-facing domain write boundary."""
        return self._writes

    @property
    def world(self) -> WorldState:
        """The current live world snapshot."""
        return self._engine.world

    @property
    def feed(self) -> FeedMonitor:
        """Return the engine feed monitor (diagnostics and availability)."""
        return self._engine.feed

    @property
    def deadlines(self) -> tuple[NodeDeadline, ...]:
        """Return the engine's outstanding deadlines."""
        return self._engine.deadlines

    @property
    def supervision_task(self) -> asyncio.Task[None] | None:
        """Return the supervision task, if one is running."""
        return self._engine.supervision_task

    @property
    def unsupported(self) -> bool:
        """Return the transport-unsupported supervision flag."""
        return self._engine.unsupported

    @property
    def auth_failed(self) -> bool:
        """Return the auth-failed supervision flag."""
        return self._engine.auth_failed

    @property
    def terminal_error(self) -> Exception | None:
        """Return the terminal supervision error, if any."""
        return self._engine.terminal_error

    def _require_client(self) -> SessionClient:
        """Return the composed client, or fail clearly when none was given."""
        if self._closed:
            msg = "session is closed"
            raise RuntimeError(msg)
        if self._client is None:
            msg = "session has no client to discover with"
            raise RuntimeError(msg)
        return self._client

    async def refresh_catalog(self) -> DeviceCatalog:
        """Re-read discovery and announce what changed.

        Refreshes are serialized: two concurrent reads cannot install their
        snapshots out of order, which would otherwise resurrect or drop
        membership observed by the other read.
        """
        async with self._refresh_lock:
            catalog = await discover_catalog(self._require_client(), self._reseller)
            installed = self._merged_catalog(catalog)
            await self._install_catalog(installed)
            return installed

    async def read_membership(self) -> MembershipSnapshot:
        """Read the account's full membership for removal confirmation."""
        return await discover_membership(self._require_client())

    async def api_version(self) -> dict[str, Any]:
        """Read the unauthenticated API version for system health."""
        return await self._require_client().get_api_version()

    async def health_check(self) -> dict[str, Any]:
        """Read the unauthenticated health endpoint for system health."""
        return await self._require_client().health_check()

    async def node_power(self, dev_id: str, node: NodeTarget) -> int:
        """Read a PMO node's latest power sample."""
        return await self._require_client().get_node_power(dev_id, as_node_ref(node))

    async def node_samples(
        self, dev_id: str, node: NodeTarget, start_time: int, end_time: int
    ) -> list[dict[str, Any]]:
        """Read a node's energy samples for the statistics import."""
        return await self._require_client().get_node_samples(
            dev_id, as_node_ref(node), start_time, end_time
        )

    async def rtc_time(self, dev_id: str) -> dict[str, Any]:
        """Read a box's RTC for the clock-drift diagnostic."""
        return await self._require_client().get_rtc_time(dev_id)

    def _merged_catalog(self, fresh: DeviceCatalog) -> DeviceCatalog:
        """Merge a discovery snapshot with the current catalog and live state.

        An incomplete read is a union with the previous catalog: a skipped
        entry is unknown, not removed. A complete read may remove entries the
        engine no longer holds, while entries the engine still holds are kept
        so a lagging REST snapshot cannot break live facts.
        """
        devices = {device.dev_id: device for device in fresh.devices}
        nodes = {(node.dev_id, node.node_key): node for node in fresh.nodes}
        previous_devices = {device.dev_id: device for device in self._catalog.devices}
        previous_nodes = {
            (node.dev_id, node.node_key): node for node in self._catalog.nodes
        }
        if not fresh.complete:
            for dev_id, device in previous_devices.items():
                devices.setdefault(dev_id, device)
            for key, node in previous_nodes.items():
                nodes.setdefault(key, node)
        for dev_id, device_state in self._engine.world.devices.items():
            if dev_id not in devices and dev_id in previous_devices:
                devices[dev_id] = previous_devices[dev_id]
            for live_key in device_state.node_states:
                node_identity = (dev_id, live_key)
                if node_identity not in nodes and node_identity in previous_nodes:
                    nodes[node_identity] = previous_nodes[node_identity]
        return DeviceCatalog(
            devices=tuple(devices.values()),
            nodes=tuple(nodes.values()),
            complete=fresh.complete,
        )

    async def _install_catalog(self, catalog: DeviceCatalog) -> None:
        """Replace the catalog and notify subscribers of the diff."""
        diff = self._catalog.diff(catalog)
        self._catalog = catalog
        if not diff.empty:
            await self._notify_subscribers(
                CatalogChanged(diff, complete=catalog.complete)
            )

    async def _notify_subscribers(self, change: Change | CatalogChanged) -> None:
        """Await one change on every subscriber, isolating failures."""
        for handler in list(self._subscribers):
            try:
                await handler(change)
            except Exception:  # one bad subscriber must not starve the rest
                _LOGGER.exception("Session subscriber raised; continuing")

    def node(self, dev_id: str, node: NodeTarget) -> NodeState | None:
        """Return the live node state, or None."""
        return self._engine.node(dev_id, as_node_key(node))

    def device(self, dev_id: str) -> DeviceState | None:
        """Return the live device state, or None."""
        return self._engine.device(dev_id)

    def subscribe(self, handler: CatalogChangeHandler) -> Callable[[], None]:
        """Subscribe to engine changes and catalog diffs; return unsubscribe."""
        self._subscribers.append(handler)

        def _unsubscribe() -> None:
            with contextlib.suppress(ValueError):
                self._subscribers.remove(handler)

        return _unsubscribe

    async def _on_engine_change(self, change: Change) -> None:
        """Project membership evidence into the catalog, then fan out."""
        diff = self._catalog_membership(change)
        if diff is not None and not diff.empty:
            await self._notify_subscribers(CatalogChanged(diff))
        await self._notify_subscribers(change)

    def _catalog_membership(  # noqa: PLR0911 - one branch per change kind
        self, change: Change
    ) -> CatalogDiff | None:
        """Apply one engine membership change to the catalog."""
        if isinstance(change, NodeAdded):
            node_type, _separator, addr = change.node_key.partition("/")
            if not node_type or not addr.isdigit():
                return None
            if self._catalog.node(change.dev_id, change.node_key) is not None:
                return None
            catalog = self._catalog
            if catalog.device(change.dev_id) is None:
                catalog = catalog.with_device(
                    DeviceEntry(
                        dev_id=change.dev_id,
                        home_id=None,
                        name=change.dev_id,
                        model_id=None,
                        sw_version=None,
                        serial_number=None,
                        reseller=self._reseller,
                    )
                )
            live = self._engine.node(change.dev_id, change.node_key)
            updated = catalog.with_node(
                NodeEntry(
                    dev_id=change.dev_id,
                    node_type=node_type,
                    addr=int(addr),
                    name=change.name,
                    version=live.version if live is not None and live.version else {},
                    setup=live.setup if live is not None else {},
                    status=live.status if live is not None else {},
                )
            )
            diff = self._catalog.diff(updated)
            self._catalog = updated
            return diff
        if isinstance(change, NodeRemoved):
            if self._catalog.node(change.dev_id, change.node_key) is None:
                return None
            updated = self._catalog.without_node(change.dev_id, change.node_key)
        elif isinstance(change, DeviceRemoved):
            if self._catalog.device(change.dev_id) is None:
                return None
            updated = self._catalog.without_device(change.dev_id)
        else:
            return None
        diff = self._catalog.diff(updated)
        self._catalog = updated
        return diff

    async def ingest_event(self, event: object) -> None:
        """Replay one protocol event through the engine."""
        await self._engine.handle_event(event)  # type: ignore[arg-type]

    async def replay_membership_nodes(
        self, dev_id: str, raw_nodes: Sequence[object]
    ) -> None:
        """Replay a confirmed membership node list into the engine, add-only.

        This is the adapter's heal path when REST contradicts a catalog
        removal; constructing the protocol event stays in the session. The
        replayed list is the union of the REST entries and the engine's
        current node keys, so a lagging REST snapshot can add nodes but never
        delete a node the live store already holds. The entries stay raw: the
        engine already skips non-Mapping entries, and coercing them here would
        turn a partially malformed list into a failed heal.
        """
        entries = list(raw_nodes)
        seen: set[tuple[str, str]] = set()
        for entry in entries:
            if not isinstance(entry, Mapping):
                continue
            node_type = entry.get("type")
            addr = entry.get("addr")
            if isinstance(node_type, str) and addr is not None:
                seen.add((node_type, str(addr)))
        device = self._engine.world.devices.get(dev_id)
        if device is not None:
            for key in device.node_states:
                node_type, _separator, addr = key.partition("/")
                if not node_type or not addr.isdigit():
                    continue
                identity = (node_type, addr)
                if identity in seen:
                    continue
                entries.append({"type": node_type, "addr": int(addr)})
                seen.add(identity)
        await self.ingest_event(
            Update(
                dev_id=dev_id,
                path="/mgr/nodes",
                body={"nodes": entries},
            )
        )

    def facts(self, dev_id: str, node: NodeTarget) -> NodeFacts:
        """Return the live-precedence facts projection."""
        key = as_node_key(node)
        return self._catalog.facts(dev_id, key, self.node(dev_id, key))

    def view(self, dev_id: str, node: NodeTarget) -> NodeView:
        """Return read-only accessors over the merged discovery/live projection."""
        return NodeView.from_facts(self.facts(dev_id, node))

    def resume(self) -> None:
        """Start or re-supervise the session's own transport.

        The initial start uses this as well as recovery after a terminal exit;
        a closed session is a no-op so a late monitor re-probe cannot raise.
        """
        if self._closed:
            return
        if self._transport is None:
            msg = "session has no transport to resume"
            raise RuntimeError(msg)
        self._engine.supervise(self._transport)

    async def close(self, *, transport_timeout: float | None = None) -> None:
        """Stop supervision, detach subscribers, then release wire components.

        Supervision stops first so it cannot restart the transport behind the
        teardown. ``transport_timeout`` bounds the transport's own close for
        callers that cannot wait on a wedged socket.
        """
        # Mark closed before the first await so a concurrent resume() cannot
        # restart the transport while teardown is in flight. A second caller
        # waits for the first teardown to finish instead of returning early.
        if self._closed:
            await self._close_done.wait()
            return
        self._closed = True
        transport = self._transport
        client = self._client
        self._transport = None
        self._client = None
        self._unsubscribe_engine()
        self._subscribers.clear()
        try:
            await self._engine.stop()
        finally:
            try:
                if transport is not None:
                    if transport_timeout is None:
                        await transport.close()
                    else:
                        try:
                            await asyncio.wait_for(transport.close(), transport_timeout)
                        except TimeoutError:  # pragma: no cover - defensive teardown
                            _LOGGER.warning("transport close timed out")
            except Exception:
                _LOGGER.warning("transport close failed", exc_info=True)
            finally:
                try:
                    if client is not None and hasattr(client, "close"):
                        await client.close()
                except Exception:
                    _LOGGER.warning("client close failed", exc_info=True)
                self._close_done.set()
