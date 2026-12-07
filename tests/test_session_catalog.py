"""The catalog owns discovery facts; the session projects live slots over it."""

from __future__ import annotations

import inspect
from unittest.mock import AsyncMock

import pytest

from smartbox.core.engine import SmartboxEngine
from smartbox.core.state import NodeState
from smartbox.device.capabilities import NodeFacts
from smartbox.protocol import NodeRef, Snapshot
from smartbox.protocol.reseller import AvailableResellers
from smartbox.session import (
    DeviceCatalog,
    DeviceEntry,
    NodeEntry,
    SessionWrites,
    SmartboxSession,
    as_node_ref,
)

RESELLER = AvailableResellers(api_url="api").reseller
SETUP = {"factory_options": {"boost_config": 3}, "extra_options": {"boost_time": 60}}
STATUS = {
    "units": "C",
    "stemp": "20.0",
    "boost_modes_available": ["temp_and_time"],
}


def _catalog(*, setup: dict | None = None, status: dict | None = None) -> DeviceCatalog:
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
        nodes=(
            NodeEntry(
                "dev-1",
                "htr",
                0,
                "Hallway",
                {"pid": "0134", "fw_version": "1.9"},
                setup if setup is not None else SETUP,
                status if status is not None else STATUS,
            ),
        ),
    )


def test_catalog_lookup_and_identity() -> None:
    catalog = _catalog()
    node = catalog.node("dev-1", "htr/0")
    assert node is not None
    assert node.node_key == "htr/0"
    assert node.node_id == "dev-1_0"
    assert node.pid == "0134"
    assert node.fw_version == "1.9"
    assert catalog.device("dev-1").name == "Garage"  # type: ignore[union-attr]
    assert [item.name for item in catalog.nodes if item.dev_id == "dev-1"] == [
        "Hallway"
    ]


def test_discovery_projection_uses_catalog() -> None:
    facts = _catalog().facts("dev-1", "htr/0")
    assert isinstance(facts, NodeFacts)
    assert facts.pid == "0134"
    assert facts.fw_version == "1.9"
    assert dict(facts.setup.raw) == SETUP
    assert facts.status == STATUS
    assert facts.brand_name == RESELLER.name
    assert facts.box_power_limit_available is True


def test_live_projection_wins_wholesale() -> None:
    state = NodeState(
        status={"units": "F", "stemp": "70.0"},
        setup={"factory_options": {"boost_config": 2}},
        version={"pid": "011D", "fw_version": "2.0"},
    )
    facts = _catalog().facts("dev-1", "htr/0", state)
    assert facts.pid == "011D"
    assert facts.fw_version == "2.0"
    assert dict(facts.setup.raw) == state.setup
    assert facts.status == state.status


def test_live_projection_falls_back_per_version_field() -> None:
    state = NodeState(version={"pid": "011D"})
    facts = _catalog().facts("dev-1", "htr/0", state)
    assert facts.pid == "011D"
    assert facts.fw_version == "1.9"
    assert dict(facts.setup.raw) == SETUP
    assert facts.status == STATUS


def test_catalog_diff_reports_added_and_removed_entries() -> None:
    before = _catalog()
    renamed_device = DeviceEntry(
        "dev-1",
        "home-1",
        "Garage 2",
        "product",
        "1.9",
        "serial",
        RESELLER,
    )
    after = before.with_device(renamed_device).with_node(
        NodeEntry("dev-1", "htr", 1, "Kitchen", {"pid": "081c"})
    )
    diff = before.diff(after)

    assert [node.name for node in diff.nodes_added] == ["Kitchen"]
    assert diff.nodes_removed == ()
    assert diff.devices_added == ()
    assert diff.devices_removed == ()
    assert not diff.empty

    reverse = after.diff(before)
    assert reverse.nodes_removed == (("dev-1", "htr/1"),)
    assert reverse.devices_added == ()
    assert reverse.devices_removed == ()


def test_catalog_removal_helpers_drop_dependent_entries() -> None:
    catalog = _catalog().without_node("dev-1", "htr/0")
    assert catalog.nodes == ()

    catalog = _catalog().without_device("dev-1")
    assert catalog.devices == ()
    assert catalog.nodes == ()


def test_identical_catalogs_produce_an_empty_diff() -> None:
    catalog = _catalog()
    assert catalog.diff(_catalog()).empty


def test_empty_live_slots_fall_back_to_discovery() -> None:
    facts = _catalog().facts("dev-1", "htr/0", NodeState())
    assert dict(facts.setup.raw) == SETUP
    assert facts.status == STATUS


def test_unknown_node_is_an_error() -> None:
    with pytest.raises(KeyError, match="catalog"):
        _catalog().facts("dev-1", "htr/9")


def test_session_facade_exposes_the_domain_write_surface() -> None:
    engine_writes = {
        name
        for name, _member in inspect.getmembers(SmartboxEngine, inspect.isfunction)
        if name.startswith("set_")
    }
    facade = {
        name
        for name, _member in inspect.getmembers(SessionWrites, inspect.isfunction)
        if name.startswith("set_")
    }
    # Low-level wire primitives stay engine-only; SessionWrites's domain
    # commands (set_setpoint, set_mode, set_profile, set_lock, set_boost,
    # set_storage_intent) orchestrate them over merged NodeFacts.
    engine_only = {
        "set_boost_legacy",
        "set_storage_mode",
        "set_htr_mod_status",
        "set_lock_endpoint",
    }
    assert engine_only.isdisjoint(facade)
    assert not hasattr(SessionWrites, "engage_modified_auto")
    assert (engine_writes - engine_only) <= facade
    assert {"set_profile", "set_storage_intent"} <= facade
    assert hasattr(SessionWrites, "apply_boost_plan")


@pytest.mark.asyncio
async def test_membership_replay_keeps_malformed_entries_for_the_engine() -> None:
    session = SmartboxSession(catalog=DeviceCatalog(), engine=SmartboxEngine())
    # The engine logs and skips the malformed entry; the heal path must not
    # fail before it gets there.
    await session.replay_membership_nodes(
        "dev-1", ["not-a-node", {"type": "htr", "addr": 0}]
    )


def test_session_projects_catalog_and_engine_state() -> None:
    engine = SmartboxEngine()
    session = SmartboxSession(catalog=_catalog(), engine=engine)
    ref = NodeRef("htr", "0")
    assert session.catalog.facts("dev-1", "htr/0").pid == "0134"
    assert session.catalog.facts("dev-1", ref).pid == "0134"
    assert session.catalog.node("dev-1", ref) == session.catalog.node("dev-1", "htr/0")
    assert session.facts("dev-1", "htr/0").pid == "0134"
    assert session.facts("dev-1", ref).pid == "0134"
    assert session.view("dev-1", "htr/0").units() == "C"
    assert session.view("dev-1", ref).units() == "C"
    assert session.node("dev-1", "htr/0") is None
    assert session.node("dev-1", ref) is None
    assert session.device("dev-1") is None
    assert session.writes is session.writes
    with pytest.raises(KeyError, match="catalog"):
        session.view("dev-1", "htr/9")
    with pytest.raises(ValueError, match="malformed"):
        as_node_ref("htr")


async def test_session_subscribe_returns_an_unsubscribe() -> None:
    engine = SmartboxEngine()
    session = SmartboxSession(catalog=DeviceCatalog(), engine=engine)
    seen: list[object] = []

    async def handler(change: object) -> None:
        seen.append(change)

    async def ignore(_change: object) -> None:
        return None

    unsubscribe = session.subscribe(handler)
    unsubscribe()
    engine.subscribe(ignore)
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
    assert seen == []


async def test_session_writes_delegates_the_named_operations() -> None:
    engine = SmartboxEngine()
    writes = SessionWrites(engine)
    ref = NodeRef("htr", "0")

    mocks = {
        name: AsyncMock()
        for name in (
            "set_easy",
            "set_runback",
            "set_target_charge",
            "set_setpoint",
        )
    }
    for name, mock in mocks.items():
        setattr(engine, name, mock)

    await writes.set_easy("dev-1", ref, enabled=True)
    await writes.set_runback("dev-1", ref, enabled=False)
    await writes.set_target_charge("dev-1", ref, 100)
    await writes.set_setpoint("dev-1", ref, 21.0, "C")

    mocks["set_easy"].assert_awaited_once_with("dev-1", ref, enabled=True)
    mocks["set_runback"].assert_awaited_once_with("dev-1", ref, enabled=False)
    mocks["set_target_charge"].assert_awaited_once_with("dev-1", ref, 100)
    mocks["set_setpoint"].assert_awaited_once_with("dev-1", ref, 21.0, "C")


def test_node_hardware_version_reads_only_a_non_empty_string() -> None:
    node = NodeEntry("dev-1", "htr", 0, "Hallway", {"hw_version": "1.2"})
    assert node.hw_version == "1.2"
    assert NodeEntry("dev-1", "htr", 0, "Hallway").hw_version is None


def test_facts_for_an_unknown_device_is_an_error() -> None:
    with pytest.raises(KeyError, match="not in the catalog"):
        _catalog().facts("dev-9", "htr/0")


def test_facts_need_the_device_not_just_the_node() -> None:
    catalog = DeviceCatalog(nodes=(NodeEntry("dev-1", "htr", 0, "Hallway"),))
    with pytest.raises(KeyError, match="device dev-1"):
        catalog.facts("dev-1", "htr/0")
