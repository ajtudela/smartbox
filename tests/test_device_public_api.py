"""The package facade is the curated downstream API.

First-party code imports submodules directly; this test freezes what external
consumers may rely on.
"""

from __future__ import annotations

import smartbox
from smartbox import device


def test_root_package_binds_device() -> None:
    assert smartbox.device is device


EXPECTED = {
    "AWAY_OFFSET_BOUNDS_C",
    "AWAY_OFFSET_BOUNDS_F",
    "BOOST_TIME_MAX",
    "BOOST_TIME_MIN",
    "BOOST_TIME_STEP",
    "DEFAULT_BOOST_TEMP",
    "DEFAULT_BOOST_TIME",
    "NODE_ENERGY_TYPES",
    "PRODUCT_CODES",
    "PRODUCT_CODE_LABELS",
    "RUNBACK_TIME_DEFAULT",
    "RUNBACK_TIME_MAX",
    "RUNBACK_TIME_STEP",
    "AutoOverrideWrite",
    "BoostOptions",
    "BoostPlan",
    "BoostPlanError",
    "BoostPreferences",
    "BoostShape",
    "BoostWrite",
    "Capabilities",
    "Check",
    "Controller",
    "ControllerLimits",
    "ControllerProfile",
    "FullBoostWrite",
    "HtrModPolicy",
    "HtrModWrite",
    "LegacyBoostWrite",
    "LockState",
    "LockShape",
    "ModePlan",
    "ModeWrite",
    "NodeFacts",
    "NodeView",
    "OperationRefusedError",
    "POWER_LIMIT_MAX",
    "ProductCode",
    "Reason",
    "SetpointPlan",
    "SetpointWrite",
    "SettingsShape",
    "SetupView",
    "ChargingSlot",
    "StorageActivity",
    "StorageBoostWrite",
    "StorageIntent",
    "StorageShape",
    "StorageWrite",
    "ThermostatShape",
    "accepts_extra_options",
    "available_modes",
    "boost_end_datetime",
    "charge_level",
    "charging_days",
    "charging_slot",
    "check_boost_mode",
    "check_charging_schedule",
    "check_control_mode",
    "check_easy",
    "check_max_stemp_limit",
    "check_node_power_limit",
    "check_prog_temps",
    "check_runback",
    "check_storage_lock",
    "check_storage_ui_mode",
    "checks_for",
    "facts_for",
    "code_info",
    "control_mode_choices",
    "control_mode_label",
    "conflicting_easy_runback",
    "controller_for",
    "controller_limits",
    "eco_split",
    "current_mode",
    "current_prog_profile",
    "controller_health_fields",
    "is_heater_surface",
    "htr_mod_setpoint_limits",
    "is_node_off",
    "is_thermostat_surface",
    "next_prog_change",
    "next_thermostat_change",
    "plan_boost",
    "plan_mode_write",
    "plan_profile_write",
    "plan_runback",
    "plan_setpoint_write",
    "power_reading",
    "product_code",
    "profile_from_wire",
    "resolve_boost_write",
    "resolve_profile",
    "runback_max_minutes",
    "resolve_stored_profile",
    "runback_parameters",
    "require",
    "rtc_time_to_datetime",
    "snap_to_grid",
    "storage_activity",
    "supports_duty_cycle",
    "target_temperature",
    "thermostat_shape",
    "thermostat_temperature_at",
    "wire_profile",
    "write_for",
}


def test_public_facade_is_exact() -> None:
    assert set(device.__all__) == EXPECTED
    assert len(device.__all__) == len(EXPECTED)
    for name in EXPECTED:
        assert getattr(device, name) is not None, name


def test_implementation_details_stay_in_their_modules() -> None:
    for name in (
        "PROFILES_BASE",
        "PROFILES_HTR_MOD",
        "UI_MIN_TEMP_C",
        "HTR_WIRE",
        "boost_available",
        "is_elnur_storage",
        "ui_mode_options",
        "HeaterController",
        "StorageController",
        "ThermostatController",
        "UnsupportedController",
        "check_boost",
        "check_htr_mod_status",
        "check_legacy_boost",
        "check_storage_mode",
        "check_target_charge",
        "check_thermostat_prog",
        "control_mode_available",
    ):
        assert not hasattr(device, name), name
