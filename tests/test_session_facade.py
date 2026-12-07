"""The session's domain write boundary and lifecycle edges."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import cast

import pytest

from smartbox.device import BoostPlan, StorageIntent
from smartbox.protocol.client import NodeRef
from smartbox.session import (
    DeviceCatalog,
    DeviceEntry,
    NodeEntry,
    SessionWrites,
    SmartboxSession,
)


class RecordingEngine:
    """Record every named write the domain boundary emits."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[object, ...], dict[str, object]]] = []

    def node(self, _dev_id: str, _key: str) -> None:
        return None

    def subscribe(self, _handler: object):
        return lambda: None

    def __getattr__(self, name: str):
        async def record(*args: object, **kwargs: object) -> None:
            self.calls.append((name, args, kwargs))

        return record


def _session_with_node(
    node_type: str = "htr",
    addr: int = 0,
    *,
    pid: str | None = "01320000",
    fw_version: str | None = "1.9",
    setup: dict[str, object] | None = None,
    status: dict[str, object] | None = None,
) -> tuple[SmartboxSession, RecordingEngine]:
    engine = RecordingEngine()
    version: dict[str, str] = {}
    if pid is not None:
        version["pid"] = pid
    if fw_version is not None:
        version["fw_version"] = fw_version
    catalog = DeviceCatalog(
        devices=(DeviceEntry("d", None, "Box", None, None, None),),
        nodes=(
            NodeEntry(
                dev_id="d",
                node_type=node_type,
                addr=addr,
                name="Hall",
                version=version,
                setup=setup or {},
                status=status or {},
            ),
        ),
    )
    session = SmartboxSession(
        catalog=catalog,
        engine=engine,  # type: ignore[arg-type]
    )
    return session, engine


async def test_the_facade_forwards_domain_writes_with_ref_and_string_keys() -> None:
    engine = RecordingEngine()
    writes = SessionWrites(engine)  # type: ignore[arg-type]
    node = NodeRef("htr", "0")

    await writes.set_setpoint("d", node, 21.0, "C")
    await writes.set_mode("d", "htr/0", "auto")
    await writes.set_profile("d", "htr/0", "comfort")
    await writes.set_lock("d", "htr/0", locked=True)
    await writes.set_target_charge("d", node, 100)
    await writes.set_thermostat_prog("d", "thm/0", {"0": [{"m": 60, "t": 20.0}]}, "C")
    await writes.set_charging_conf(
        "d", node, active_days=[1] * 7, slot_1={"start": 0, "end": 60}
    )
    await writes.set_storage_ui_mode("d", node, 2)
    await writes.set_boost_mode(
        "d",
        "htr/0",
        active=True,
        mode="runback",
        temperature=20.0,
        time_minutes=60,
    )
    await writes.set_easy("d", node, enabled=True)
    await writes.set_runback("d", node, enabled=True)
    await writes.set_boost(
        "d", "htr/0", on=True, temperature=20.0, time_minutes=60, legacy=True
    )
    await writes.set_prog_temps(
        "d",
        "htr/0",
        ice_temp=7.0,
        eco_temp=18.0,
        comf_temp=21.0,
        units="C",
        changed="comf_temp",
        bounds_c={"comf_temp": (10.0, 24.0)},
        offset_c=1.0,
    )
    await writes.set_setup_value("d", node, "window_mode_enabled", value=True)
    await writes.set_prog_resolution("d", "htr/0", 1)
    await writes.set_window_mode("d", node, enabled=True)
    await writes.set_true_radiant("d", node, enabled=True)
    await writes.set_away_offset("d", node, 2.0)
    await writes.set_max_stemp_limit(
        "d", node, 24.0, "C", bounds_c={"comf_temp": (10.0, 24.0)}, offset_c=1.0
    )
    await writes.set_priority("d", node, "high")
    await writes.set_control_mode("d", node, 2)
    await writes.set_extra_options("d", node, {"boost_temp": "21.0"})
    await writes.set_node_power_limit("d", node, 2000)
    await writes.set_prog("d", node, {"0": [0] * 24})
    await writes.set_away("d", away=False)
    await writes.set_power_limit("d", 6000)

    assert [name for name, _args, _kwargs in engine.calls] == [
        "set_setpoint",
        "set_mode",
        "set_htr_mod_status",
        "set_lock",
        "set_target_charge",
        "set_thermostat_prog",
        "set_charging_conf",
        "set_storage_ui_mode",
        "set_boost_mode",
        "set_easy",
        "set_runback",
        "set_extra_options",
        "set_boost",
        "set_prog_temps",
        "set_setup_value",
        "set_prog_resolution",
        "set_window_mode",
        "set_true_radiant",
        "set_away_offset",
        "set_max_stemp_limit",
        "set_priority",
        "set_control_mode",
        "set_extra_options",
        "set_node_power_limit",
        "set_prog",
        "set_away",
        "set_power_limit",
    ]


async def test_domain_set_setpoint_routes_modified_auto_and_htr_mod() -> None:
    session, engine = _session_with_node(
        setup={"modified_auto_span": 60},
        status={"mode": "auto", "units": "C", "stemp": "19.0"},
    )
    await session.writes.set_setpoint("d", "htr/0", 21.5)
    assert engine.calls == [
        ("engage_modified_auto", ("d", NodeRef("htr", "0"), 21.5, "C"), {})
    ]

    mod_session, mod_engine = _session_with_node(
        node_type="htr_mod",
        pid="010A0000",
        status={
            "mode": "manual",
            "on": True,
            "selected_temp": "comfort",
            "comfort_temp": "21.0",
            "eco_offset": "4.0",
            "units": "C",
        },
    )
    await mod_session.writes.set_setpoint("d", "htr_mod/0", 22.0)
    assert mod_engine.calls[0][0] == "set_htr_mod_status"
    assert mod_engine.calls[0][2]["comfort_temp"] == 22.0


async def test_domain_set_lock_routes_status_and_lock_endpoint() -> None:
    acm_session, acm_engine = _session_with_node(
        node_type="acm",
        pid="081C0000",
        setup={"units": "C"},
    )
    await acm_session.writes.set_lock("d", "acm/0", locked=True)
    assert acm_engine.calls == [
        ("set_lock_endpoint", ("d", NodeRef("acm", "0"), 1), {})
    ]
    acm_engine.calls.clear()
    await acm_session.writes.set_lock("d", "acm/0", 2)
    assert acm_engine.calls == [
        ("set_lock_endpoint", ("d", NodeRef("acm", "0"), 2), {})
    ]


async def test_domain_easy_and_runback_clear_conflicting_mode_first() -> None:
    session, engine = _session_with_node(
        status={"easy": False, "runback": True, "units": "C"}
    )
    await session.writes.set_easy("d", "htr/0", enabled=True)
    assert engine.calls == [
        ("set_runback", ("d", NodeRef("htr", "0")), {"enabled": False}),
        ("set_easy", ("d", NodeRef("htr", "0")), {"enabled": True}),
    ]

    session2, engine2 = _session_with_node(
        status={"easy": True, "runback": False, "units": "C"}
    )
    await session2.writes.set_runback("d", "htr/0", enabled=True)
    assert engine2.calls == [
        ("set_easy", ("d", NodeRef("htr", "0")), {"enabled": False}),
        ("set_runback", ("d", NodeRef("htr", "0")), {"enabled": True}),
    ]


async def test_domain_storage_intent_dispatches_charge_and_mode() -> None:
    session, engine = _session_with_node(
        node_type="acm",
        pid="08250000",
        setup={"factory_options": {"ui_mode": 2}},
    )
    await session.writes.set_storage_intent("d", "acm/0", StorageIntent.HEAT)
    assert engine.calls == [("set_target_charge", ("d", NodeRef("acm", "0"), 100), {})]
    with pytest.raises(ValueError, match="not supported"):
        await session.writes.set_storage_intent("d", "acm/0", StorageIntent.AUTO)

    session2, engine2 = _session_with_node(
        node_type="acm",
        pid="081C0000",
        setup={"units": "C"},
    )
    await session2.writes.set_storage_intent("d", "acm/0", StorageIntent.OFF)
    assert engine2.calls == [("set_mode", ("d", NodeRef("acm", "0"), "off"), {})]


async def test_domain_max_stemp_limit_and_prog_temps_resolve_bounds_in_celsius() -> (
    None
):
    session, engine = _session_with_node(
        pid="01320000",
        fw_version="1.9",
        setup={"units": "F", "max_stemp_limit": "24.0"},
    )
    await session.writes.set_max_stemp_limit("d", "htr/0", 72.0)
    assert engine.calls[0][0] == "set_max_stemp_limit"
    assert engine.calls[0][1] == ("d", NodeRef("htr", "0"), 72.0, "F")
    bounds_c = cast("dict[str, list[float]]", engine.calls[0][2]["bounds_c"])
    assert bounds_c["comf_temp"][1] == pytest.approx(22.0)

    engine.calls.clear()
    await session.writes.set_prog_temps(
        "d", "htr/0", ice_temp=45.0, eco_temp=64.0, comf_temp=70.0, changed="comf_temp"
    )
    assert engine.calls[0][0] == "set_prog_temps"
    assert engine.calls[0][2]["units"] == "F"
    bounds_c = cast("dict[str, list[float]]", engine.calls[0][2]["bounds_c"])
    assert bounds_c["comf_temp"][1] == pytest.approx(24.0)


async def test_domain_apply_boost_plan_dispatches_legacy_and_full() -> None:
    session, engine = _session_with_node(
        setup={"factory_options": {"boost_config": 2}},
        status={"units": "C"},
    )
    await session.writes.apply_boost_plan(
        "d", "htr/0", BoostPlan(mode=None, temperature=22.0, minutes=60, legacy=True)
    )
    assert [name for name, _a, _k in engine.calls] == ["set_extra_options", "set_boost"]

    engine.calls.clear()
    await session.writes.apply_boost_plan(
        "d",
        "htr/0",
        BoostPlan(mode="temp_and_time", temperature=22.0, minutes=60, legacy=False),
    )
    assert engine.calls == [
        (
            "set_boost_mode",
            ("d", NodeRef("htr", "0")),
            {
                "active": True,
                "mode": "temp_and_time",
                "temperature": 22.0,
                "time_minutes": 60,
            },
        )
    ]


@dataclass
class SlowEngine:
    """An engine whose stop blocks until the test releases it."""

    started: asyncio.Event = field(default_factory=asyncio.Event)
    release: asyncio.Event = field(default_factory=asyncio.Event)

    async def stop(self) -> None:
        self.started.set()
        await self.release.wait()

    def subscribe(self, _handler: object):
        return lambda: None


@dataclass
class ClosingTransport:
    closed: bool = False

    async def close(self) -> None:
        self.closed = True


@dataclass
class ClosingClient:
    closed: bool = False

    async def close(self) -> None:
        self.closed = True


async def test_concurrent_close_waits_for_the_first_teardown() -> None:
    engine = SlowEngine()
    transport = ClosingTransport()
    client = ClosingClient()
    session = SmartboxSession(
        catalog=DeviceCatalog(),
        engine=engine,  # type: ignore[arg-type]
        transport=transport,  # type: ignore[arg-type]
        client=client,  # type: ignore[arg-type]
    )

    first = asyncio.create_task(session.close())
    await engine.started.wait()
    second = asyncio.create_task(session.close())
    await asyncio.sleep(0)
    assert not second.done()

    engine.release.set()
    await asyncio.gather(first, second)
    assert session.closed
    assert transport.closed
    assert client.closed


async def test_session_set_boost_reads_discovery_view_before_live_frames() -> None:
    """SessionWrites.set_boost resolves FULL/v2 encoding from catalog facts."""
    session, engine = _session_with_node(
        setup={
            "factory_options": {"boost_config": 2},
            "extra_options": {"version": 2},
        },
        status={"units": "F"},
    )
    await session.writes.set_boost(
        "d", "htr/0", on=True, temperature=70.0, time_minutes=60
    )
    assert engine.calls == [
        (
            "set_extra_options",
            ("d", NodeRef("htr", "0"), {"boost_temp": "21.0", "boost_time": 60}),
            {},
        ),
        ("set_boost", ("d", NodeRef("htr", "0"), True), {}),
    ]


async def test_thermostat_prog_resolves_units_from_the_node_view() -> None:
    session, engine = _session_with_node(
        node_type="thm", pid="0004", status={"units": "F"}
    )
    await session.writes.set_thermostat_prog(
        "d", "thm/0", {"0": [{"m": 60, "t": 68.0}]}, units=None
    )
    assert engine.calls[0][0] == "set_thermostat_prog"
    assert engine.calls[0][1][-1] == "F"
