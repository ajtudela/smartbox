"""Session accessors, projections and teardown edges."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from smartbox.core.engine import SmartboxEngine
from smartbox.core.state import Change, DeviceRemoved, NodeAdded, NodeRemoved
from smartbox.protocol import NodeRef, Snapshot
from smartbox.protocol.auth import ManagedTokenSource
from smartbox.protocol.reseller import AvailableResellers
from smartbox.session import (
    CatalogChanged,
    DeviceCatalog,
    DeviceEntry,
    NodeEntry,
    SmartboxSession,
)
from smartbox.session.session import ws_user_transport

RESELLER = AvailableResellers(api_url="api").reseller


def _catalog() -> DeviceCatalog:
    return DeviceCatalog(
        devices=(
            DeviceEntry(
                "dev-1",
                "home-1",
                "Garage",
                "product",
                "1.9",
                "serial",
                RESELLER,
                box_power_limit_available=True,
            ),
        ),
        nodes=(NodeEntry("dev-1", "htr", 0, "Hallway"),),
    )


def test_session_exposes_the_engine_and_component_state() -> None:
    engine = SmartboxEngine()
    session = SmartboxSession(catalog=DeviceCatalog(), engine=engine)
    assert session.token_expiry is None
    assert session.transport_facts == {}
    assert session.world is engine.world
    assert session.feed is engine.feed
    assert session.deadlines == engine.deadlines
    assert session.supervision_task is engine.supervision_task
    assert session.unsupported is engine.unsupported
    assert session.auth_failed is engine.auth_failed
    assert session.terminal_error is engine.terminal_error


async def test_closed_session_refuses_client_reads() -> None:
    session = SmartboxSession(catalog=DeviceCatalog(), engine=SmartboxEngine())
    await session.close()
    with pytest.raises(RuntimeError, match="closed"):
        await session.health_check()


class ReadClient:
    """The read surface the session forwards to the client."""

    async def get_grouped_devices(self) -> object:
        return [{"id": "home-1", "devs": [{"dev_id": "dev-1"}]}]

    async def get_nodes(self, dev_id: str) -> object:  # noqa: ARG002
        return []

    async def health_check(self) -> dict[str, object]:
        return {"status": "ok"}

    async def get_node_power(self, dev_id: str, node: NodeRef) -> int:  # noqa: ARG002
        return 42

    async def get_node_samples(
        self,
        dev_id: str,  # noqa: ARG002
        node: NodeRef,  # noqa: ARG002
        from_epoch: int,
        to_epoch: int,  # noqa: ARG002
    ) -> list[dict[str, object]]:
        return [{"t": from_epoch}]

    async def get_rtc_time(self, dev_id: str) -> dict[str, object]:  # noqa: ARG002
        return {"d": 1}


async def test_session_delegates_the_client_reads() -> None:
    client = ReadClient()
    session = SmartboxSession(
        catalog=DeviceCatalog(),
        engine=SmartboxEngine(),
        client=client,  # type: ignore[arg-type]
    )
    membership = await session.read_membership()
    assert membership.dev_ids == frozenset({"dev-1"})
    assert await session.health_check() == {"status": "ok"}
    assert await session.node_power("dev-1", "htr/0") == 42
    assert await session.node_samples("d", NodeRef("htr", "0"), 1, 2) == [{"t": 1}]
    assert await session.rtc_time("dev-1") == {"d": 1}


async def test_merged_catalog_keeps_engine_state_when_discovery_lags() -> None:
    engine = SmartboxEngine()
    session = SmartboxSession(catalog=_catalog(), engine=engine)
    await engine.handle_event(
        Snapshot(
            [
                {
                    "id": "home-1",
                    "devs": [
                        {
                            "dev_id": "dev-1",
                            "devData": {"nodes": [{"type": "htr", "addr": 0}]},
                        }
                    ],
                }
            ]
        )
    )

    merged = session._merged_catalog(DeviceCatalog())
    assert merged.device("dev-1") is not None
    assert merged.node("dev-1", "htr/0") is not None


async def test_a_failing_subscriber_does_not_block_the_rest() -> None:
    engine = SmartboxEngine()
    session = SmartboxSession(catalog=DeviceCatalog(), engine=engine)
    seen: list[object] = []

    async def bad(_change: Change | CatalogChanged) -> None:
        msg = "subscriber failed"
        raise RuntimeError(msg)

    async def good(change: Change | CatalogChanged) -> None:
        seen.append(change)

    session.subscribe(bad)  # type: ignore[arg-type]
    session.subscribe(good)
    await engine.handle_event(
        Snapshot(
            [
                {
                    "id": "home-1",
                    "devs": [
                        {
                            "dev_id": "dev-1",
                            "devData": {"nodes": [{"type": "htr", "addr": 0}]},
                        }
                    ],
                }
            ]
        )
    )
    assert seen


def test_membership_projection_ignores_unknown_and_malformed_entries() -> None:
    session = SmartboxSession(catalog=_catalog(), engine=SmartboxEngine())
    assert session._catalog_membership(NodeAdded("dev-1", "bad")) is None
    assert session._catalog_membership(NodeRemoved("dev-1", "htr/9")) is None
    assert session._catalog_membership(DeviceRemoved("dev-9")) is None
    diff = session._catalog_membership(DeviceRemoved("dev-1"))
    assert diff is not None
    assert diff.devices_removed == ("dev-1",)


async def test_resume_after_close_is_a_noop() -> None:
    session = SmartboxSession(catalog=DeviceCatalog(), engine=SmartboxEngine())
    await session.close()
    session.resume()
    assert session.supervision_task is None


def test_resume_without_a_transport_is_an_error() -> None:
    session = SmartboxSession(catalog=DeviceCatalog(), engine=SmartboxEngine())
    with pytest.raises(RuntimeError, match="no transport"):
        session.resume()


async def test_resume_starts_supervision_with_a_transport() -> None:
    class Transport:
        def subscribe(self, handler: object) -> None: ...

        async def run(self) -> None: ...

        async def close(self) -> None: ...

    session = SmartboxSession(
        catalog=DeviceCatalog(),
        engine=SmartboxEngine(),
        transport=Transport(),  # type: ignore[arg-type]
    )
    session.resume()
    assert session.supervision_task is not None
    await session.close()


async def test_close_bounds_the_transport_and_survives_client_errors() -> None:
    class Transport:
        def subscribe(self, handler: object) -> None: ...

        async def run(self) -> None: ...

        async def close(self) -> None: ...

    class Client:
        async def close(self) -> None:
            msg = "client close failed"
            raise RuntimeError(msg)

    session = SmartboxSession(
        catalog=DeviceCatalog(),
        engine=SmartboxEngine(),
        transport=Transport(),  # type: ignore[arg-type]
        client=Client(),  # type: ignore[arg-type]
    )
    await session.close(transport_timeout=1.0)


def test_ws_user_transport_builds_the_production_transport() -> None:
    class Auth:
        async def get_token(self) -> object:
            return SimpleNamespace(access_token="access")

    transport = ws_user_transport(
        ManagedTokenSource(Auth()),  # type: ignore[arg-type]
        "https://example.test",
    )
    assert transport is not None
