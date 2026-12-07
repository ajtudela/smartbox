"""Boost and runback planning: the request shape per family and config.

Ported from the integration's activation matrix, which pins what each family
sends; the integration keeps monitoring it until it calls the planner here.
"""

from __future__ import annotations

import pytest

from smartbox.core.state import NodeState
from smartbox.device import (
    BoostPlan,
    BoostPlanError,
    BoostPreferences,
    FullBoostWrite,
    LegacyBoostWrite,
    NodeFacts,
    NodeView,
    StorageBoostWrite,
    plan_boost,
    plan_runback,
    resolve_boost_write,
)
from smartbox.protocol.values import celsius_to_node_units

LEGACY = True
ENDPOINT = False
FULL = {"factory_options": {"boost_config": 3}}
TEMP = {"boost_modes_available": ["temp_and_time"]}
FIXED = {"boost_modes_available": ["max_temp_fixed_time"]}
BOTH = {"boost_modes_available": ["temp_and_time", "max_temp_fixed_time"]}
RUNBACK = {"boost_modes_available": ["temp_and_time", "runback"]}
C20 = {"units": "C", "stemp": "20.0"}


def _facts(pid: str, setup: dict, node_type: str = "htr") -> NodeFacts:
    return NodeFacts(node_type, pid, "1.9", setup)


def _state(pid: str, setup: dict, status: dict) -> NodeState:
    return NodeState(
        status=dict(status),
        setup=dict(setup),
        version={"pid": pid, "fw_version": "1.9"},
    )


@pytest.mark.parametrize(
    ("pid", "setup", "status", "prefs", "expected", "node_type"),
    [
        pytest.param(
            "01320000",
            {"factory_options": {"boost_config": 2}},
            C20,
            None,
            BoostPlan(None, 21.0, 60, legacy=ENDPOINT),
            "htr",
            id="helki-config2-device-defaults",
        ),
        pytest.param(
            "011A0000",
            FULL,
            C20,
            None,
            BoostPlan(None, 21.0, 60, legacy=LEGACY),
            "htr",
            id="triac-full-legacy-override",
        ),
        pytest.param(
            "014C0000",
            {"factory_options": {"boost_config": 1}},
            C20,
            None,
            BoostPlan(None, None, None, legacy=ENDPOINT),
            "htr",
            id="atc-config1-fixed",
        ),
        pytest.param(
            "014C0000",
            {"factory_options": {"boost_config": 2}},
            C20,
            None,
            BoostPlan(None, 21.0, 60, legacy=ENDPOINT),
            "htr",
            id="atc-config2-temp-time",
        ),
        pytest.param(
            "01170000",
            {"factory_options": {"boost_config": 2}},
            C20,
            None,
            BoostPlan(None, None, None, legacy=LEGACY),
            "htr",
            id="haverland-fixed-time-at-config2",
        ),
        pytest.param(
            "011D0000",
            FULL,
            C20,
            None,
            BoostPlan("max_temp_fixed_time", None, None, legacy=ENDPOINT),
            "htr",
            id="haverland-wifi-full-fixed-endpoint",
        ),
        pytest.param(
            "01340000",
            FULL,
            {"units": "C", "stemp": "20.0", **TEMP},
            None,
            BoostPlan("temp_and_time", 21.0, 60, legacy=ENDPOINT),
            "htr",
            id="wifi-full-temp-and-time-device-defaults",
        ),
        pytest.param(
            "01340000",
            FULL,
            {"units": "C", "stemp": "20.0", **BOTH},
            BoostPreferences(boost_temp_c=23.0, boost_time=120),
            BoostPlan("temp_and_time", 23.0, 120, legacy=ENDPOINT),
            "htr",
            id="wifi-full-temp-and-time-preferences",
        ),
        pytest.param(
            "01340000",
            FULL,
            {"units": "C", "stemp": "20.0", **FIXED},
            None,
            BoostPlan("max_temp_fixed_time", None, None, legacy=ENDPOINT),
            "htr",
            id="wifi-full-fixed-only",
        ),
        pytest.param(
            "081C0000",
            {
                "factory_options": {"boost_config": 1},
                "extra_options": {"boost_temp": "20.0", "boost_time": 60},
            },
            C20,
            None,
            BoostPlan(None, 20.0, 60, legacy=ENDPOINT),
            "acm",
            id="storage-config1-keeps-parameters",
        ),
        pytest.param(
            "081C0000",
            {
                "factory_options": {"boost_config": 2},
                "extra_options": {"boost_temp": "20.0", "boost_time": 60},
            },
            C20,
            None,
            BoostPlan(None, 20.0, 60, legacy=ENDPOINT),
            "acm",
            id="helki-storage-boost",
        ),
        pytest.param(
            "081C0000",
            {
                "factory_options": {"boost_config": 3},
                "extra_options": {"boost_temp": "20.0", "boost_time": 60},
            },
            C20,
            None,
            BoostPlan(None, 20.0, 60, legacy=False),
            "acm",
            id="storage-config3-stays-on-boost",
        ),
        pytest.param(
            "082E0000",
            {
                "factory_options": {"boost_config": 3},
                "extra_options": {"boost_temp": "20.0", "boost_time": 60},
            },
            C20,
            None,
            BoostPlan(None, 20.0, 60, legacy=False),
            "acm",
            id="storage-config3-2e-stays-on-boost",
        ),
    ],
)
def test_boost_request_shape(
    pid: str,
    setup: dict,
    status: dict,
    prefs: BoostPreferences | None,
    expected: BoostPlan,
    node_type: str,
) -> None:
    facts = _facts(pid, setup, node_type).with_state(_state(pid, setup, status))
    plan = plan_boost(facts, prefs)
    assert plan == expected


def test_boost_plan_uses_the_discovery_status_without_state() -> None:
    facts = NodeFacts(
        "htr",
        "01340000",
        "1.9",
        FULL,
        status={"units": "C", "stemp": "20.0", **TEMP},
    )
    plan = plan_boost(facts)
    assert plan == BoostPlan("temp_and_time", 21.0, 60, legacy=ENDPOINT)


def test_runback_cap_reads_the_discovery_setup_without_state() -> None:
    setup = {
        **FULL,
        "extra_options": {"max_runback_time": 60},
    }
    facts = NodeFacts(
        "htr",
        "01340000",
        "1.9",
        setup,
        status={"units": "C", "stemp": "20.0", **RUNBACK},
    )
    with pytest.raises(BoostPlanError) as err:
        plan_runback(
            facts,
            BoostPreferences(runback_temp_c=20.0, runback_time=90),
        )
    assert (err.value.kind, err.value.reason) == ("runback", "duration_out_of_range")


@pytest.mark.parametrize("status", [{}, {"boost_modes_available": []}])
def test_full_boost_without_a_mode_is_refused(status: dict) -> None:
    facts = _facts("01340000", FULL).with_state(
        _state("01340000", FULL, {"units": "C", "stemp": "20.0", **status})
    )
    with pytest.raises(BoostPlanError) as err:
        plan_boost(facts)
    assert (err.value.kind, err.value.reason) == ("boost", "mode_unavailable")


@pytest.mark.parametrize(
    ("prefs", "kind", "reason"),
    [
        (BoostPreferences(boost_time=90), "boost", "duration_step"),
        (BoostPreferences(boost_temp_c=50.0), "boost", "temperature_out_of_range"),
        (BoostPreferences(boost_time=2000), "boost", "duration_out_of_range"),
        (BoostPreferences(runback_time=2000), "runback", "duration_out_of_range"),
    ],
)
def test_parameters_are_validated(
    prefs: BoostPreferences, kind: str, reason: str
) -> None:
    setup = FULL
    status = {"units": "C", "stemp": "20.0", **RUNBACK}
    facts = _facts("01340000", setup).with_state(_state("01340000", setup, status))
    with pytest.raises(BoostPlanError) as err:
        if kind == "runback":
            plan_runback(facts, prefs)
        else:
            plan_boost(facts, prefs)
    assert (err.value.kind, err.value.reason) == (kind, reason)


def test_temperature_units_follow_the_node() -> None:
    setup = FULL
    status = {"units": "F", "stemp": "68.0", **TEMP}
    facts = _facts("01340000", setup).with_state(_state("01340000", setup, status))
    plan = plan_boost(facts, BoostPreferences(boost_temp_c=21.0))
    assert plan.temperature == celsius_to_node_units(21.0, "F")


def test_discovery_only_fahrenheit_facts_still_plan_in_fahrenheit() -> None:
    setup = FULL
    facts = NodeFacts(
        "htr",
        "01340000",
        "1.9",
        setup,
        status={"units": "F", "stemp": "68.0", **TEMP},
    )
    plan = plan_boost(facts, BoostPreferences(boost_temp_c=21.0))
    assert plan.temperature == celsius_to_node_units(21.0, "F")


def test_malformed_runback_temperature_falls_back_to_stemp() -> None:
    setup = {
        "factory_options": {"boost_config": 3},
        "extra_options": {"default_runback_temp": "not-a-temperature"},
    }
    status = {"units": "C", "stemp": "20.0", **RUNBACK}
    facts = _facts("01340000", setup).with_state(_state("01340000", setup, status))
    plan = plan_runback(facts)
    assert plan.temperature == 20.0


def test_a_malformed_device_value_is_refused() -> None:
    setup = {
        "factory_options": {"boost_config": 2},
        "extra_options": {"boost_temp": "bad", "boost_time": 60},
    }
    facts = _facts("01320000", setup).with_state(_state("01320000", setup, C20))
    with pytest.raises(BoostPlanError) as err:
        plan_boost(facts)
    assert (err.value.kind, err.value.reason) == ("boost", "parameters_required")


def test_runback_request_shape() -> None:
    setup = FULL
    status = {"units": "C", "stemp": "20.0", **RUNBACK}
    facts = _facts("01340000", setup).with_state(_state("01340000", setup, status))
    plan = plan_runback(
        facts,
        BoostPreferences(runback_temp_c=18.0, runback_time=60),
    )
    assert plan == BoostPlan("runback", 18.0, 60, legacy=ENDPOINT)


def test_runback_requires_the_advertised_mode() -> None:
    setup = FULL
    facts = _facts("01340000", setup).with_state(
        _state("01340000", setup, {"units": "C", **TEMP})
    )
    with pytest.raises(BoostPlanError) as err:
        plan_runback(facts)
    assert (err.value.kind, err.value.reason) == ("runback", "requires_full_boost")


def test_resolve_boost_write_routes_full_and_legacy_heaters() -> None:
    full = NodeView(NodeState(setup={"factory_options": {"boost_config": 3}}))
    assert resolve_boost_write(
        "htr", full, on=True, temperature=21.5, time_minutes=120
    ) == FullBoostWrite(
        active=True, mode="temp_and_time", temperature=21.5, time_minutes=120
    )
    assert resolve_boost_write("htr", full, on=False) == FullBoostWrite(active=False)
    assert resolve_boost_write(
        "htr", full, on=True, temperature=21.0, time_minutes=60, legacy=True
    ) == LegacyBoostWrite(
        on=True, extra_options={"boost_temp": "21.0", "boost_time": 60}
    )


def test_resolve_boost_write_encodes_fahrenheit_v2_and_handles_missing_version() -> (
    None
):
    v2 = NodeView(
        NodeState(
            status={"units": "F"},
            setup={
                "factory_options": {"boost_config": 2},
                "extra_options": {"version": 2},
            },
        )
    )
    assert resolve_boost_write(
        "htr", v2, on=True, temperature=70.0, time_minutes=60
    ) == LegacyBoostWrite(
        on=True, extra_options={"boost_temp": "21.0", "boost_time": 60}
    )
    setup_only_v2 = NodeView(
        NodeState(
            status={},
            setup={"units": "F", "extra_options": {"version": 2}},
        )
    )
    assert resolve_boost_write(
        "htr", setup_only_v2, on=True, temperature=70.0, time_minutes=60
    ) == LegacyBoostWrite(
        on=True, extra_options={"boost_temp": "21.0", "boost_time": 60}
    )
    no_version = NodeView(
        NodeState(
            status={"units": "F"},
            setup={"factory_options": {"boost_config": 2}, "extra_options": {}},
        )
    )
    assert resolve_boost_write(
        "htr", no_version, on=True, temperature=70.0, time_minutes=60
    ) == LegacyBoostWrite(
        on=True, extra_options={"boost_temp": "70.0", "boost_time": 60}
    )


def test_resolve_boost_write_handles_storage_fallbacks_and_deactivation() -> None:
    setup_only_f = NodeView(
        NodeState(
            status={},
            setup={"units": "F", "extra_options": {"version": 2, "boost_temp": "22.0"}},
        )
    )
    assert resolve_boost_write("acm", setup_only_f, on=True) == StorageBoostWrite(
        on=True, temperature=72.0, time_minutes=60, units="F"
    )
    manual = NodeView(NodeState(setup={"operational_mode": 1}))
    assert resolve_boost_write("acm", manual, on=False) == StorageBoostWrite(
        on=False, restore_mode="manual"
    )
    auto = NodeView(NodeState(setup={"operational_mode": 0}))
    assert resolve_boost_write("acm", auto, on=False) == StorageBoostWrite(
        on=False, restore_mode="auto"
    )


def test_a_family_without_boost_is_unsupported() -> None:
    with pytest.raises(BoostPlanError) as err:
        plan_boost(NodeFacts("htr", "000D", "1.9"))
    assert (err.value.kind, err.value.reason) == ("boost", "unsupported")


def test_a_malformed_duration_is_refused() -> None:
    setup = {
        "factory_options": {"boost_config": 2},
        "extra_options": {"boost_time": "bad"},
    }
    facts = _facts("01320000", setup).with_state(_state("01320000", setup, C20))
    with pytest.raises(BoostPlanError) as err:
        plan_boost(facts)
    assert (err.value.kind, err.value.reason) == ("boost", "parameters_required")
