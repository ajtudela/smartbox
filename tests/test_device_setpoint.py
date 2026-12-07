"""Target temperature and the htr_mod setpoint policy, ported expectations.

The integration keeps its copies until it calls these; the cases come from its
mapping tests (boost before mode, the device profile before the programme, the
Fahrenheit grid, the comfort/eco split).
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from smartbox.device import (
    AutoOverrideWrite,
    HtrModWrite,
    ModeWrite,
    SetpointWrite,
    eco_split,
    htr_mod_setpoint_limits,
    is_node_off,
    plan_mode_write,
    plan_profile_write,
    plan_setpoint_write,
    snap_to_grid,
    target_temperature,
)
from smartbox.device.profile import htr_mod_policy

POLICY = htr_mod_policy(None)
NOW = datetime(2026, 11, 23, 5, 0, tzinfo=UTC)  # Monday, slot 5


def test_plain_targets() -> None:
    assert target_temperature("htr", {"mode": "manual", "stemp": "21.0"}) == 21.0
    assert target_temperature("htr", {"mode": "off", "stemp": "21.0"}) is None
    assert target_temperature("acm", {"mode": "off", "stemp": "21.0"}) is None
    assert target_temperature("acm", {"mode": "manual", "stemp": "21.0"}) == 21.0
    # Storage telemetry may omit stemp on the classic/accumulator families.
    assert target_temperature("acm", {"mode": "manual"}) is None
    assert target_temperature("acm", {"mode": "off"}) is None


def test_boost_owns_the_target_before_the_mode() -> None:
    frame = {"mode": "off", "boost": True, "stemp": "20.0"}
    assert target_temperature("htr", frame) == 20.0
    assert target_temperature("acm", frame) == 20.0


def test_malformed_numbers_read_as_none() -> None:
    assert target_temperature("htr", {"mode": "manual", "stemp": "bad"}) is None
    status = {
        "mode": "manual",
        "on": True,
        "selected_temp": "comfort",
        "comfort_temp": "bad",
        "eco_offset": "4.0",
    }
    assert target_temperature("htr_mod", status) is None
    status = {
        "mode": "manual",
        "on": True,
        "selected_temp": "eco",
        "comfort_temp": "20.0",
        "eco_offset": "bad",
    }
    assert target_temperature("htr_mod", status) is None


def test_a_missing_key_reports_the_key() -> None:
    with pytest.raises(KeyError, match="stemp"):
        target_temperature("htr", {"mode": "manual"})


def test_htr_mod_prefers_the_device_profile() -> None:
    status = {
        "mode": "auto",
        "on": True,
        "comfort_temp": "21.0",
        "eco_offset": "4.0",
        "ice_temp": "7.0",
        "selected_temp": "comfort",
    }
    assert target_temperature("htr_mod", status, {"1": [2] * 24}, now=NOW) == 21.0
    assert (
        target_temperature(
            "htr_mod", {**status, "selected_temp": "eco"}, {"1": [3] * 24}, now=NOW
        )
        == 17.0
    )
    assert (
        target_temperature(
            "htr_mod", {**status, "selected_temp": "ice"}, {"1": [3] * 24}, now=NOW
        )
        == 7.0
    )
    assert (
        target_temperature(
            "htr_mod", {**status, "selected_temp": "off"}, {"1": [3] * 24}, now=NOW
        )
        is None
    )


def test_htr_mod_auto_falls_back_to_the_programme() -> None:
    status = {
        "mode": "auto",
        "on": True,
        "comfort_temp": "21.0",
        "eco_offset": "4.0",
        "ice_temp": "7.0",
    }
    assert target_temperature("htr_mod", status, {"1": [3] * 24}, now=NOW) == 21.0
    assert target_temperature("htr_mod", status, {"1": [2] * 24}, now=NOW) == 17.0
    assert target_temperature("htr_mod", status, {"1": [1] * 24}, now=NOW) == 7.0
    assert target_temperature("htr_mod", status, {"1": [0] * 24}, now=NOW) is None
    bogus = {**status, "selected_temp": "bogus"}
    assert target_temperature("htr_mod", bogus, {"1": [3] * 24}, now=NOW) == 21.0


def test_htr_mod_manual_unexpected_profile_still_reports() -> None:
    status = {
        "mode": "manual",
        "on": True,
        "selected_temp": "bogus",
        "comfort_temp": "21.0",
        "eco_offset": "4.0",
    }
    with pytest.raises(KeyError, match="selected_temp"):
        target_temperature("htr_mod", status)


def test_setpoint_limits() -> None:
    assert POLICY is not None
    assert htr_mod_setpoint_limits({"selected_temp": "comfort"}, POLICY) == (
        10.0,
        28.0,
    )
    assert htr_mod_setpoint_limits({"selected_temp": "eco"}, POLICY) == (10.0, 28.0)
    assert htr_mod_setpoint_limits(
        {"selected_temp": "ice", "ice_temp": "7"}, POLICY
    ) == (7.0, 7.0)
    assert htr_mod_setpoint_limits({"selected_temp": "off"}, POLICY) == (10.0, 28.0)
    assert htr_mod_setpoint_limits({}, POLICY) is None


def test_setpoint_limits_on_the_fahrenheit_grid() -> None:
    assert POLICY is not None
    limits = htr_mod_setpoint_limits({"selected_temp": "comfort", "units": "F"}, POLICY)
    assert limits == (50.0, 82.0)


def test_snap_and_split() -> None:
    assert POLICY is not None
    assert snap_to_grid(20.3, 0.5) == 20.5
    assert snap_to_grid(20.8, 0.5) == 21.0
    assert snap_to_grid(20.4, 1.0) == 20.0
    # An offset inside the ladder keeps the stored comfort.
    assert eco_split(17, 21.0, POLICY) == (21, 4)
    # A target below the ladder keeps the biggest offset.
    assert eco_split(12, 21.0, POLICY) == (20, 8)


def test_plan_setpoint_plain_and_auto_override() -> None:
    assert plan_setpoint_write("htr", {"units": "C"}, 21.3) == SetpointWrite("C")
    assert plan_setpoint_write("acm", {"units": "F"}, 78) == SetpointWrite("F")
    assert plan_setpoint_write(
        "htr",
        {"units": "C", "mode": "auto"},
        21.5,
        {"modified_auto_span": 6},
    ) == AutoOverrideWrite("C")
    assert plan_setpoint_write(
        "htr",
        {"units": "C", "mode": "manual"},
        21.5,
        {"modified_auto_span": 6},
    ) == SetpointWrite("C")


def test_plan_setpoint_htr_mod_comfort_and_eco() -> None:
    status = {
        "mode": "manual",
        "selected_temp": "comfort",
        "comfort_temp": "22.0",
        "eco_offset": "4.0",
        "units": "C",
    }
    assert plan_setpoint_write("htr_mod", status, 20.5) == HtrModWrite(
        on=True,
        mode="manual",
        selected_temp="comfort",
        comfort_temp=21.0,
        eco_offset="4.0",
        units="C",
    )
    assert plan_setpoint_write("htr_mod", status, 17.0) == HtrModWrite(
        on=True,
        mode="manual",
        selected_temp="eco",
        comfort_temp=22.0,
        eco_offset="5.0",
        units="C",
    )
    assert plan_setpoint_write("htr", status, 21.5, model_code="0A") == HtrModWrite(
        on=True,
        mode="manual",
        selected_temp="comfort",
        comfort_temp=22.0,
        eco_offset="4.0",
        units="C",
    )


def test_plan_setpoint_htr_mod_rejects_ice_and_off_grid_targets() -> None:
    with pytest.raises(ValueError, match="ice mode"):
        plan_setpoint_write(
            "htr_mod",
            {"mode": "auto", "selected_temp": "ice", "ice_temp": "7", "units": "C"},
            7,
        )
    with pytest.raises(ValueError, match="accepts 10-28"):
        plan_setpoint_write(
            "htr_mod",
            {
                "mode": "manual",
                "selected_temp": "comfort",
                "comfort_temp": "22.0",
                "eco_offset": "4.0",
                "units": "C",
            },
            29.0,
        )


def test_plan_setpoint_htr_mod_preserves_a_null_eco_offset() -> None:
    assert plan_setpoint_write(
        "htr_mod",
        {
            "mode": "manual",
            "selected_temp": "comfort",
            "comfort_temp": "22.0",
            "eco_offset": None,
            "units": "C",
        },
        21.0,
    ) == HtrModWrite(
        on=True,
        mode="manual",
        selected_temp="comfort",
        comfort_temp=21.0,
        eco_offset=None,
        units="C",
    )


def test_plan_setpoint_htr_mod_fahrenheit_keeps_the_legacy_body() -> None:
    assert plan_setpoint_write(
        "htr_mod",
        {
            "mode": "manual",
            "selected_temp": "comfort",
            "comfort_temp": "70.0",
            "eco_offset": "0.0",
            "units": "F",
        },
        69.0,
    ) == HtrModWrite(
        on=True,
        mode="manual",
        selected_temp="comfort",
        comfort_temp=69.0,
        eco_offset="0.0",
        units="F",
    )


def test_plan_mode_plain_and_htr_mod() -> None:
    assert plan_mode_write("htr", {}, "off") == ModeWrite("off")
    assert plan_mode_write("htr", {}, "manual") == ModeWrite("manual")
    assert plan_mode_write("htr", {}, "heat") == ModeWrite("manual")
    assert plan_mode_write("htr", {}, "auto") == ModeWrite("auto")
    status = {"selected_temp": "eco"}
    assert plan_mode_write("htr_mod", status, "off") == HtrModWrite(on=False)
    assert plan_mode_write("htr_mod", status, "manual") == HtrModWrite(
        on=True, mode="manual", selected_temp="eco"
    )
    assert plan_mode_write("htr_mod", status, "auto") == HtrModWrite(
        on=True, mode="auto"
    )
    assert plan_mode_write("htr", status, "manual", model_code="0A") == HtrModWrite(
        on=True, mode="manual", selected_temp="eco"
    )
    assert plan_mode_write("htr_mod", status, "presence") == HtrModWrite(
        on=True, mode="presence"
    )
    with pytest.raises(ValueError):
        plan_mode_write("htr", {}, "heatpump")


def test_thm_code_28_keeps_the_modified_auto_override() -> None:
    """Code 28 is a heater surface, not the plain thermostat controller."""
    setup = {"modified_auto_span": 30}
    status = {"mode": "auto", "units": "C", "stemp": "20.0"}
    assert plan_setpoint_write(
        "thm", status, 21.0, setup, model_code="28"
    ) == AutoOverrideWrite(units="C")


def test_other_thm_codes_use_the_plain_setpoint_body() -> None:
    setup = {"modified_auto_span": 30}
    status = {"mode": "auto", "units": "C", "stemp": "20.0"}
    assert plan_setpoint_write(
        "thm", status, 21.0, setup, model_code="04"
    ) == SetpointWrite(units="C")


def test_lowercase_htr_mod_code_is_normalized() -> None:
    status = {
        "mode": "manual",
        "on": True,
        "selected_temp": "comfort",
        "comfort_temp": "21.0",
        "eco_offset": "4.0",
        "units": "C",
    }
    assert target_temperature("htr_mod", status, model_code="0a") == 21.0
    assert is_node_off("htr_mod", {"on": False}, "0a") is True


def test_setpoint_limits_in_auto_use_the_global_range() -> None:
    assert POLICY is not None
    assert htr_mod_setpoint_limits({"mode": "auto"}, POLICY) == (
        POLICY.global_min_c,
        POLICY.comfort_c[1],
    )


def test_setpoint_limits_for_ice_read_none_when_missing_or_invalid() -> None:
    assert POLICY is not None
    assert htr_mod_setpoint_limits({"selected_temp": "ice"}, POLICY) is None
    assert (
        htr_mod_setpoint_limits({"selected_temp": "ice", "ice_temp": "bad"}, POLICY)
        is None
    )


def test_plan_setpoint_requires_the_units() -> None:
    with pytest.raises(KeyError, match="units"):
        plan_setpoint_write("htr", {}, 20.0)
    with pytest.raises(KeyError, match="units"):
        plan_setpoint_write("htr", {"units": 1}, 20.0)


def test_plan_setpoint_fahrenheit_eco_adds_the_offset() -> None:
    status = {
        "selected_temp": "eco",
        "units": "F",
        "eco_offset": "4.0",
        "comfort_temp": "70.0",
    }
    assert plan_setpoint_write("htr_mod", status, 65.0) == HtrModWrite(
        on=True,
        mode="manual",
        selected_temp="eco",
        comfort_temp=69.0,
        eco_offset="4.0",
        units="F",
    )


def test_plan_setpoint_fahrenheit_numeric_eco_offset_is_text() -> None:
    status = {
        "selected_temp": "comfort",
        "units": "F",
        "eco_offset": 4,
        "comfort_temp": "70.0",
    }
    plan = plan_setpoint_write("htr_mod", status, 69.0)
    assert isinstance(plan, HtrModWrite)
    assert plan.eco_offset == "4"
    status["eco_offset"] = object()
    with pytest.raises(KeyError, match="eco_offset"):
        plan_setpoint_write("htr_mod", status, 69.0)


def test_plan_setpoint_fahrenheit_eco_offset_bool_is_rejected() -> None:
    status = {
        "selected_temp": "eco",
        "units": "F",
        "eco_offset": True,
        "comfort_temp": "70.0",
    }
    with pytest.raises(KeyError, match="eco_offset"):
        plan_setpoint_write("htr_mod", status, 65.0)


def test_plan_setpoint_rejects_an_unknown_profile() -> None:
    status = {"selected_temp": "bogus", "units": "F", "eco_offset": "0"}
    with pytest.raises(KeyError, match="bogus"):
        plan_setpoint_write("htr_mod", status, 20.0)


def test_plan_profile_write_handles_off_and_unknown() -> None:
    assert plan_profile_write("off") == HtrModWrite(on=False)
    with pytest.raises(ValueError, match="Unknown profile"):
        plan_profile_write("bogus")


def test_plan_mode_write_rejects_an_unknown_htr_mod_mode() -> None:
    with pytest.raises(ValueError, match="Unsupported mode"):
        plan_mode_write("htr_mod", {}, "bogus")


def test_is_node_off_covers_plain_and_htr_mod() -> None:
    assert is_node_off("htr", {"mode": "off"}) is True
    assert is_node_off("htr", {"mode": "manual"}) is False


def test_eco_split_keeps_the_smallest_offset_above_the_ladder() -> None:
    assert POLICY is not None
    low = POLICY.offset_c[0]
    assert eco_split(28, 21.0, POLICY) == (28 + low, low)


def test_htr_mod_target_is_none_when_off() -> None:
    assert target_temperature("htr_mod", {"mode": "off"}) is None


def test_htr_mod_missing_selected_temp_reports_the_key() -> None:
    with pytest.raises(KeyError, match="selected_temp"):
        target_temperature("htr_mod", {"mode": "manual", "on": True})
