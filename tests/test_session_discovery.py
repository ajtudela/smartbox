"""Neutral discovery and the session's catalog membership projection."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any

import pytest

from smartbox.core.engine import SmartboxEngine
from smartbox.protocol import SmartboxError, Snapshot
from smartbox.protocol.errors import AuthError, TransportUnavailableError
from smartbox.protocol.reseller import AvailableResellers
from smartbox.session import (
    CatalogChanged,
    DeviceCatalog,
    DeviceEntry,
    NodeEntry,
    SmartboxSession,
    discover_catalog,
    discover_membership,
)

RESELLER = AvailableResellers(api_url="api").reseller


class FakeClient:
    """The read surface discovery uses, over one small account."""

    def __init__(
        self,
        *,
        node: Mapping[str, Any] | None = None,
        nodes: list[Any] | None = None,
        power_limit: object | None = None,
        dev_data: object | None = None,
        status: Mapping[str, Any] | None = None,
        setup: Mapping[str, Any] | None = None,
        version: Mapping[str, Any] | None = None,
    ) -> None:
        self.node = dict(node or {"type": "htr", "addr": 0, "name": "Hallway"})
        self.nodes = [self.node] if nodes is None else nodes
        self.power_limit = {"power_limit": 100} if power_limit is None else power_limit
        self.dev_data = dev_data
        self.status = dict(status or {"units": "C", "stemp": "20.0"})
        self.setup = dict(setup or {"factory_options": {"boost_config": 3}})
        self.version = dict(version or {"pid": "0134", "fw_version": "1.9"})
        self.closed = False

    async def get_grouped_devices(self) -> object:
        return [
            {
                "id": "home-1",
                "devs": [
                    {
                        "dev_id": "dev-1",
                        "name": "Garage",
                        "product_id": "product",
                        "fw_version": "1.9",
                        "serial_id": "serial",
                    }
                ],
            }
        ]

    async def get_nodes(self, dev_id: str) -> object:  # noqa: ARG002
        return self.nodes

    async def get_power_limit(self, dev_id: str) -> object:  # noqa: ARG002
        return self.power_limit

    async def get_dev_data(self, dev_id: str) -> object:  # noqa: ARG002
        return self.dev_data

    async def get_node_status(self, dev_id: str, node: object) -> object:  # noqa: ARG002
        return self.status

    async def get_node_setup(self, dev_id: str, node: object) -> object:  # noqa: ARG002
        return self.setup

    async def get_node_version(self, dev_id: str, node: object) -> object:  # noqa: ARG002
        return self.version

    async def close(self) -> None:
        self.closed = True


class MissingDevsClient(FakeClient):
    async def get_grouped_devices(self) -> object:
        return [{"id": "home-1"}]


async def test_missing_devs_marks_a_catalog_incomplete() -> None:
    catalog = await discover_catalog(  # type: ignore[arg-type]
        MissingDevsClient(), RESELLER
    )
    assert catalog.complete is False
    assert catalog.devices == ()


async def test_missing_devs_fails_a_membership_confirmation() -> None:
    with pytest.raises(SmartboxError, match="no devs list"):
        await discover_membership(MissingDevsClient())  # type: ignore[arg-type]


async def test_discover_catalog_builds_the_neutral_snapshot() -> None:
    catalog = await discover_catalog(FakeClient(), RESELLER)  # type: ignore[arg-type]

    assert catalog.complete is True
    device = catalog.device("dev-1")
    assert device is not None
    assert device.name == "Garage"
    assert device.model_id == "product"
    assert device.sw_version == "1.9"
    assert device.serial_number == "serial"
    assert device.reseller is RESELLER
    node = catalog.node("dev-1", "htr/0")
    assert node is not None
    assert node.name == "Hallway"
    assert node.pid == "0134"
    assert node.model_code == "34"
    assert dict(node.setup) == {"factory_options": {"boost_config": 3}}


async def test_discovery_skips_unsupported_wire_types() -> None:
    client = FakeClient(
        node={"type": "towel", "addr": 0, "name": "Rail"},
        nodes=[{"type": "towel", "addr": 0, "name": "Rail"}],
    )
    catalog = await discover_catalog(client, RESELLER)  # type: ignore[arg-type]

    node = catalog.node("dev-1", "towel/0")
    assert node is not None
    assert node.version == {}
    assert node.setup == {}
    assert node.status == {}


async def test_discovery_marks_a_malformed_node_incomplete() -> None:
    client = FakeClient(nodes=[{"name": "no type"}])
    catalog = await discover_catalog(client, RESELLER)  # type: ignore[arg-type]

    assert catalog.complete is False
    assert catalog.nodes == ()


async def test_confirmed_boxless_keeps_the_capability_off() -> None:
    client = FakeClient(
        power_limit={},
        dev_data={"nodes": [], "away_status": {}, "htr_system": {}},
    )
    catalog = await discover_catalog(client, RESELLER)  # type: ignore[arg-type]

    device = catalog.device("dev-1")
    assert device is not None
    assert device.box_power_limit_available is False


async def test_membership_marks_an_unparsed_box_unconfirmed() -> None:
    client = FakeClient(nodes=[{"type": "htr", "addr": 0}, {"no": "type"}])
    membership = await discover_membership(client)  # type: ignore[arg-type]

    assert membership.dev_ids == frozenset({"dev-1"})
    assert membership.node_ids == frozenset({"dev-1_0"})
    assert membership.unconfirmed_dev_ids == frozenset({"dev-1"})
    assert membership.node_keys == {"dev-1_0": "htr/0"}
    assert membership.node_devs == {"dev-1_0": "dev-1"}


async def test_session_projects_node_added_into_the_catalog() -> None:
    engine = SmartboxEngine()
    session = SmartboxSession(catalog=DeviceCatalog(), engine=engine)
    events: list[object] = []

    async def collect(change: object) -> None:
        events.append(change)

    session.subscribe(collect)
    await session.ingest_event(
        Snapshot(
            [
                {
                    "id": "home-1",
                    "devs": [
                        {
                            "dev_id": "dev-1",
                            "devData": {
                                "nodes": [{"type": "htr", "addr": 0, "name": "Hallway"}]
                            },
                        }
                    ],
                }
            ]
        )
    )

    node = session.catalog.node("dev-1", "htr/0")
    assert node is not None
    assert node.name == "Hallway"
    assert any(
        isinstance(event, CatalogChanged) and event.diff.nodes_added for event in events
    )


async def test_session_projects_node_removed_out_of_the_catalog() -> None:
    catalog = DeviceCatalog(
        devices=(DeviceEntry("dev-1", "home-1", "Garage", None, None, None),),
        nodes=(NodeEntry("dev-1", "htr", 0, "Hallway"),),
    )
    engine = SmartboxEngine()
    session = SmartboxSession(catalog=catalog, engine=engine)
    present = Snapshot(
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
    absent = Snapshot(
        [{"id": "home-1", "devs": [{"dev_id": "dev-1", "devData": {"nodes": []}}]}]
    )
    await session.ingest_event(present)
    await session.ingest_event(absent)

    assert session.catalog.node("dev-1", "htr/0") is None


async def test_refresh_catalog_announces_the_diff() -> None:
    engine = SmartboxEngine()
    session = SmartboxSession(
        catalog=DeviceCatalog(),
        engine=engine,
        client=FakeClient(),  # type: ignore[arg-type]
        reseller=RESELLER,
    )
    events: list[object] = []

    async def collect(change: object) -> None:
        events.append(change)

    session.subscribe(collect)
    catalog = await session.refresh_catalog()

    assert catalog.node("dev-1", "htr/0") is not None
    assert len(events) == 1
    assert isinstance(events[0], CatalogChanged)
    assert events[0].diff.devices_added
    assert events[0].diff.nodes_added


async def test_session_close_releases_transport_then_client() -> None:
    order: list[str] = []

    class Transport:
        async def run(self) -> None: ...

        async def close(self) -> None:
            order.append("transport")

        def subscribe(self, handler: object) -> None: ...

    class Client(FakeClient):
        async def close(self) -> None:
            order.append("client")

    session = SmartboxSession(
        catalog=DeviceCatalog(),
        engine=SmartboxEngine(),
        client=Client(),  # type: ignore[arg-type]
        transport=Transport(),  # type: ignore[arg-type]
    )
    await session.close()

    assert order == ["transport", "client"]


async def test_refresh_without_a_client_is_an_error() -> None:
    session = SmartboxSession(catalog=DeviceCatalog(), engine=SmartboxEngine())
    with pytest.raises(RuntimeError, match="no client"):
        await session.refresh_catalog()


class EmptyClient(FakeClient):
    """Discovery client whose account read is an empty payload."""

    async def get_grouped_devices(self) -> object:
        return []


async def test_empty_discovery_is_incomplete_and_keeps_the_previous_catalog() -> None:
    previous = DeviceCatalog(
        devices=(
            DeviceEntry(
                dev_id="dev-1",
                home_id="home-1",
                name="Garage",
                model_id=None,
                sw_version=None,
                serial_number=None,
                reseller=RESELLER,
            ),
        ),
        nodes=(NodeEntry("dev-1", "htr", 0, "Hallway"),),
    )
    engine = SmartboxEngine()
    session = SmartboxSession(
        catalog=previous,
        engine=engine,
        client=EmptyClient(),  # type: ignore[arg-type]
        reseller=RESELLER,
    )
    try:
        installed = await session.refresh_catalog()
    finally:
        await session.close()
    assert installed.complete is False
    assert installed.device("dev-1") is not None
    assert installed.node("dev-1", "htr/0") is not None


async def test_empty_membership_read_is_not_an_empty_account() -> None:
    with pytest.raises(SmartboxError, match="no devices"):
        await discover_membership(EmptyClient())  # type: ignore[arg-type]


async def test_membership_replay_is_add_only() -> None:
    engine = SmartboxEngine()
    session = SmartboxSession(catalog=DeviceCatalog(), engine=engine)
    snapshot = Snapshot(
        [
            {
                "id": "home-1",
                "devs": [
                    {
                        "dev_id": "dev-1",
                        "devData": {
                            "nodes": [
                                {"type": "htr", "addr": 0},
                                {"type": "htr", "addr": 1},
                            ]
                        },
                    }
                ],
            }
        ]
    )
    await session.ingest_event(snapshot)
    await session.replay_membership_nodes("dev-1", [{"type": "htr", "addr": 0}])
    assert session.node("dev-1", "htr/0") is not None
    assert session.node("dev-1", "htr/1") is not None


class CancellingClient(FakeClient):
    """Fails one sibling read while the other is still in flight."""

    def __init__(self) -> None:
        super().__init__()
        self.power_started = asyncio.Event()
        self.power_cancelled = False

    async def get_power_limit(self, dev_id: str) -> object:  # noqa: ARG002
        self.power_started.set()
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            self.power_cancelled = True
            raise
        msg = "power read was not cancelled"
        raise AssertionError(msg)

    async def get_nodes(self, dev_id: str) -> object:  # noqa: ARG002
        await self.power_started.wait()
        msg = "nodes read failed"
        raise SmartboxError(msg)


async def test_discovery_cancels_the_sibling_read_on_failure() -> None:
    client = CancellingClient()
    with pytest.raises(SmartboxError, match="nodes read failed"):
        await discover_catalog(client, RESELLER)  # type: ignore[arg-type]
    assert client.power_cancelled


async def test_discovery_timeout_is_a_transport_error(monkeypatch) -> None:
    monkeypatch.setattr("smartbox.session.discovery.DISCOVERY_TIMEOUT", 0.01)

    class SlowClient(FakeClient):
        async def get_grouped_devices(self) -> object:
            await asyncio.sleep(1)
            return []

    with pytest.raises(TransportUnavailableError, match="timed out"):
        await discover_catalog(SlowClient(), RESELLER)  # type: ignore[arg-type]


class PayloadClient(FakeClient):
    """Discovery client with an injected account payload."""

    def __init__(self, payload: object) -> None:
        super().__init__()
        self.payload = payload

    async def get_grouped_devices(self) -> object:
        return self.payload


def _client_with_errors(
    errors: Mapping[str, Exception],
    *,
    nodes: list[Any] | None = None,
    dev_data: object | None = None,
) -> FakeClient:
    """Return a fake client whose named methods raise the given error."""
    client = FakeClient(nodes=nodes, dev_data=dev_data)
    for method, error in errors.items():

        async def raise_error(
            *_args: object, _error: Exception = error, **_kwargs: object
        ) -> object:
            raise _error

        setattr(client, method, raise_error)
    return client


@pytest.mark.parametrize(
    "error", [AuthError("rejected"), TransportUnavailableError("down")]
)
async def test_power_probe_keeps_the_surface_on_read_errors(error: Exception) -> None:
    client = _client_with_errors({"get_power_limit": error}, nodes=[])
    catalog = await discover_catalog(client, RESELLER)  # type: ignore[arg-type]
    device = catalog.device("dev-1")
    assert device is not None
    assert device.box_power_limit_available is True


@pytest.mark.parametrize(
    ("dev_data", "available"),
    [
        ([], True),
        ({"nodes": []}, True),
        ({"nodes": [], "away_status": {}}, False),
        ({"nodes": [], "away_status": {}, "htr_system": []}, True),
        (
            {
                "nodes": [],
                "away_status": {},
                "htr_system": {"power_limit": {"power_limit": 100}},
            },
            True,
        ),
        ({"nodes": [], "away_status": {}, "htr_system": {"power_limit": "junk"}}, True),
    ],
)
async def test_boxless_confirmation_needs_a_snapshot_without_a_limit(
    dev_data: object, available: bool
) -> None:
    client = _client_with_errors(
        {"get_power_limit": SmartboxError("rejected")},
        dev_data=dev_data,
        nodes=[],
    )
    catalog = await discover_catalog(client, RESELLER)  # type: ignore[arg-type]
    device = catalog.device("dev-1")
    assert device is not None
    assert device.box_power_limit_available is available


@pytest.mark.parametrize("error", [SmartboxError("missing"), OSError("missing")])
async def test_dev_data_failure_does_not_confirm_boxless(error: Exception) -> None:
    client = _client_with_errors(
        {"get_power_limit": SmartboxError("rejected"), "get_dev_data": error},
        nodes=[],
    )
    catalog = await discover_catalog(client, RESELLER)  # type: ignore[arg-type]
    device = catalog.device("dev-1")
    assert device is not None
    assert device.box_power_limit_available is True


async def test_power_payload_without_a_value_needs_snapshot_confirmation() -> None:
    client = FakeClient(
        power_limit="junk",
        dev_data={
            "nodes": [],
            "away_status": {},
            "htr_system": {"power_limit": 100},
        },
        nodes=[],
    )
    catalog = await discover_catalog(client, RESELLER)  # type: ignore[arg-type]
    device = catalog.device("dev-1")
    assert device is not None
    assert device.box_power_limit_available is True


@pytest.mark.parametrize(
    ("nodes", "complete"),
    [
        ([42], False),
        ([{"type": "htr", "addr": 0, "installed": False}], True),
        ([{"type": "htr", "addr": "bad"}], False),
    ],
)
async def test_node_entry_validation(nodes: list[Any], complete: bool) -> None:
    catalog = await discover_catalog(FakeClient(nodes=nodes), RESELLER)  # type: ignore[arg-type]
    assert catalog.complete is complete


class FailingNodeReadClient(FakeClient):
    """Fails the status read while the sibling node reads stay pending."""

    async def get_node_status(self, dev_id: str, node: object) -> object:  # noqa: ARG002
        msg = "status read failed"
        raise SmartboxError(msg)

    async def get_node_setup(self, dev_id: str, node: object) -> object:  # noqa: ARG002
        await asyncio.Event().wait()
        return {}

    async def get_node_version(self, dev_id: str, node: object) -> object:  # noqa: ARG002
        await asyncio.Event().wait()
        return {}


async def test_node_read_failure_cancels_the_sibling_reads() -> None:
    with pytest.raises(SmartboxError, match="status read failed"):
        await discover_catalog(FailingNodeReadClient(), RESELLER)  # type: ignore[arg-type]


class BadSetupClient(FakeClient):
    async def get_node_setup(self, dev_id: str, node: object) -> object:  # noqa: ARG002
        return []


async def test_non_object_setup_payload_fails_closed() -> None:
    with pytest.raises(SmartboxError, match="setup payload"):
        await discover_catalog(BadSetupClient(), RESELLER)  # type: ignore[arg-type]


class PmoClient(FakeClient):
    """A PMO node has no status read; the engine store owns its state."""

    def __init__(self) -> None:
        super().__init__(
            node={"type": "pmo", "addr": 0},
            nodes=[{"type": "pmo", "addr": 0}],
        )
        self.status_calls = 0

    async def get_node_status(self, dev_id: str, node: object) -> object:  # noqa: ARG002
        self.status_calls += 1
        return {}


async def test_pmo_nodes_skip_the_status_read() -> None:
    client = PmoClient()
    catalog = await discover_catalog(client, RESELLER)  # type: ignore[arg-type]
    assert catalog.node("dev-1", "pmo/0") is not None
    assert client.status_calls == 0


async def test_device_without_an_id_fails_discovery() -> None:
    client = PayloadClient([{"id": "home-1", "devs": [{"name": "no id"}]}])
    with pytest.raises(SmartboxError, match="dev_id"):
        await discover_catalog(client, RESELLER)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("payload", "match"),
    [({}, "grouped-devices"), ([{"id": "home-1", "devs": "x"}], "ill-typed devs")],
)
async def test_catalog_rejects_malformed_shapes(payload: object, match: str) -> None:
    client = PayloadClient(payload)
    with pytest.raises(SmartboxError, match=match):
        await discover_catalog(client, RESELLER)  # type: ignore[arg-type]


async def test_discovery_skips_malformed_homes_and_devs() -> None:
    malformed_home = await discover_catalog(
        PayloadClient([42, {"id": "home-1"}]),
        RESELLER,  # type: ignore[arg-type]
    )
    assert malformed_home.complete is False
    assert malformed_home.devices == ()

    malformed_dev = await discover_catalog(
        PayloadClient([{"id": "home-1", "devs": [42]}]),
        RESELLER,  # type: ignore[arg-type]
    )
    assert malformed_dev.complete is False
    assert malformed_dev.devices == ()


async def test_membership_marks_malformed_entries_and_skips_empty_slots() -> None:
    client = FakeClient(
        nodes=[
            42,
            {"type": "htr", "addr": 0, "installed": False},
            {"type": "htr", "addr": 0},
        ]
    )
    membership = await discover_membership(client)  # type: ignore[arg-type]
    assert membership.unconfirmed_dev_ids == frozenset({"dev-1"})
    assert membership.node_ids == frozenset({"dev-1_0"})


@pytest.mark.parametrize(
    ("payload", "match"),
    [
        ({}, "grouped-devices"),
        ([42], "not a dict with an id"),
        ([{"id": "home-1", "devs": "x"}], "ill-typed devs list"),
        ([{"id": "home-1", "devs": [42]}], "dev entry is not a dict"),
        ([{"id": "home-1", "devs": [{"name": "no id"}]}], "missing dev_id"),
    ],
)
async def test_membership_rejects_malformed_shapes(payload: object, match: str) -> None:
    client = PayloadClient(payload)
    with pytest.raises(SmartboxError, match=match):
        await discover_membership(client)  # type: ignore[arg-type]


async def test_membership_timeout_is_a_transport_error(monkeypatch) -> None:
    monkeypatch.setattr("smartbox.session.discovery.DISCOVERY_TIMEOUT", 0.01)

    class SlowClient(FakeClient):
        async def get_grouped_devices(self) -> object:
            await asyncio.sleep(1)
            return []

    with pytest.raises(TransportUnavailableError, match="timed out"):
        await discover_membership(SlowClient())  # type: ignore[arg-type]
