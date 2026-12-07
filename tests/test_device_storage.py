"""Neutral storage semantics."""

from smartbox.device.codes import PRODUCT_CODES
from smartbox.device.profile import ELNUR_STORAGE_CODES
from smartbox.device.storage import (
    ChargingSlot,
    StorageActivity,
    StorageIntent,
    available_modes,
    boost_supported,
    charge_level,
    charging_days,
    charging_slot,
    classic_accumulator,
    current_mode,
    is_elnur_stepped_storage,
    lock_endpoint,
    storage_activity,
    ui_mode_available,
    ui_mode_options,
    write_for,
)

CLASSIC = {"factory_options": {"ui_mode": 2}}
ECOMBI = {"factory_options": {"ui_mode": 0}}
HELKI_MANUAL = {"operational_mode": 0}
HELKI_AUTO = {"operational_mode": 1}


def test_classic_accumulator_uses_target_charge() -> None:
    assert classic_accumulator("0814", CLASSIC)
    assert available_modes("acm", "0814", CLASSIC) == [
        StorageIntent.HEAT,
        StorageIntent.OFF,
    ]
    assert (
        current_mode("acm", "0814", CLASSIC, {"target_charge_per": 0})
        is StorageIntent.OFF
    )
    heat = write_for("acm", "0814", CLASSIC, StorageIntent.HEAT)
    assert heat is not None
    assert (heat.kind, heat.target_charge) == ("charge", 100)
    assert write_for("acm", "0814", CLASSIC, StorageIntent.AUTO) is None


def test_ecombi_and_helki_modes() -> None:
    assert available_modes("acm", "0814", ECOMBI) == [
        StorageIntent.AUTO,
        StorageIntent.HEAT,
        StorageIntent.OFF,
    ]
    assert available_modes("acm", "081C", HELKI_MANUAL) == [
        StorageIntent.HEAT,
        StorageIntent.OFF,
    ]
    assert available_modes("acm", "081C", HELKI_AUTO) == [
        StorageIntent.AUTO,
        StorageIntent.HEAT,
        StorageIntent.OFF,
    ]
    assert (
        current_mode("acm", "081C", HELKI_AUTO, {"mode": "off", "boost": True})
        is StorageIntent.HEAT
    )


def test_water_storage_filters_and_ui_modes() -> None:
    pure = {"extra_nrg_conf": {"enabled": True, "mode": 0}}
    combined = {"extra_nrg_conf": {"enabled": True, "mode": 1}}
    assert available_modes("acm", "082A", pure) == [
        StorageIntent.HEAT,
        StorageIntent.OFF,
    ]
    assert available_modes("acm", "082A", combined) == [
        StorageIntent.AUTO,
        StorageIntent.OFF,
    ]
    assert write_for("acm", "082A", combined, StorageIntent.HEAT) is None
    assert ui_mode_options("08140000") == (
        ("Classic combined", 1),
        ("Classic accumulator", 2),
    )
    assert ui_mode_options("082A0000") == ()
    assert ui_mode_available("08140000", CLASSIC) is True
    assert ui_mode_available("08140000", ECOMBI) is False
    assert boost_supported("acm", "081C") is True
    assert boost_supported("acm", "0814") is False


def test_stepped_charge_is_code_14_only() -> None:
    assert is_elnur_stepped_storage("08140000")
    for pid in (
        "08200000",
        "08250000",
        "082A0000",
        "081C0000",
        "082E0000",
        "08170000",
        "08990000",
        None,
    ):
        assert not is_elnur_stepped_storage(pid), pid


def test_every_elnur_storage_product_offers_ui_modes() -> None:
    water = {code for code, info in PRODUCT_CODES.items() if info.water}
    for code in ELNUR_STORAGE_CODES - water:
        assert ui_mode_options(f"08{code}0000"), code


def test_e2_extra_energy_hides_auto_outside_confort() -> None:
    """The E2 controller filters AUTO when extra energy is on (mode 2 keeps it)."""
    setup = {
        "factory_options": {"ui_mode": 0},
        "extra_nrg_conf": {"enabled": True, "mode": 1},
    }
    assert StorageIntent.AUTO not in available_modes("acm", "08200000", setup)
    assert StorageIntent.AUTO not in available_modes("acm", "08250000", setup)
    assert write_for("acm", "08200000", setup, StorageIntent.AUTO) is None

    setup["extra_nrg_conf"] = {"enabled": True, "mode": 2}
    assert StorageIntent.AUTO in available_modes("acm", "08200000", setup)
    assert write_for("acm", "08200000", setup, StorageIntent.AUTO) is not None

    setup["extra_nrg_conf"] = {"enabled": False, "mode": 1}
    assert StorageIntent.AUTO in available_modes("acm", "08200000", setup)

    # Code 14 does not inherit the E2 override.
    assert StorageIntent.AUTO in available_modes("acm", "08140000", setup)


def test_storage_current_mode_and_write_branches() -> None:
    assert current_mode("htr", "04020000", {}, {}) is None
    assert (
        current_mode("acm", "08140000", CLASSIC, {"mode": "off"}) is StorageIntent.OFF
    )
    assert (
        current_mode("acm", "08140000", CLASSIC, {"target_charge_per": 0})
        is StorageIntent.OFF
    )
    assert (
        current_mode("acm", "08140000", CLASSIC, {"target_charge_per": 50})
        is StorageIntent.HEAT
    )
    assert current_mode("acm", "081C0000", HELKI_MANUAL, {}) is StorageIntent.OFF

    assert write_for("htr", "04020000", {}, StorageIntent.HEAT) is None
    heat = write_for("acm", "08140000", CLASSIC, StorageIntent.HEAT)
    assert heat is not None
    assert heat.target_charge == 100
    off = write_for("acm", "08140000", CLASSIC, StorageIntent.OFF)
    assert off is not None
    assert off.target_charge == 0
    assert write_for("acm", "08140000", CLASSIC, StorageIntent.AUTO) is None

    water = {"extra_nrg_conf": {"enabled": True, "mode": 0}}
    assert write_for("acm", "082A0000", water, StorageIntent.HEAT) is not None
    water["extra_nrg_conf"] = {"enabled": True, "mode": 1}
    assert write_for("acm", "082A0000", water, StorageIntent.HEAT) is None

    assert boost_supported("htr", "04020000") is False
    assert boost_supported("acm", "081C0000") is True
    assert boost_supported("acm", "08140000") is False
    assert lock_endpoint("acm") is True
    assert lock_endpoint("htr") is False


def test_non_storage_nodes_keep_the_plain_heater_modes() -> None:
    assert available_modes("htr", "04020000", {}) == [
        StorageIntent.HEAT,
        StorageIntent.AUTO,
        StorageIntent.OFF,
    ]


def test_storage_activity_follows_the_controller_class() -> None:
    """Elnur 14/20 use ACTIVE, the fan uses FAN/ACTIVE, Helki charging, water its level."""
    assert storage_activity("htr", "04020000", {}) is None

    assert (
        storage_activity("acm", "08140000", {"active": True}) is StorageActivity.ACTIVE
    )
    assert (
        storage_activity("acm", "08140000", {"heating": True}) is StorageActivity.ACTIVE
    )
    assert (
        storage_activity("acm", "08140000", {"charging": True}) is StorageActivity.IDLE
    )

    assert (
        storage_activity("acm", "08250000", {"venting": True, "heating": False})
        is StorageActivity.FAN
    )
    assert (
        storage_activity("acm", "08250000", {"venting": True, "heating": True})
        is StorageActivity.ACTIVE
    )
    assert (
        storage_activity("acm", "08250000", {"venting": False, "heating": True})
        is StorageActivity.IDLE
    )
    assert (
        storage_activity("acm", "08250000", {"active": True, "heating": False})
        is StorageActivity.IDLE
    )

    assert (
        storage_activity("acm", "081C0000", {"charging": True})
        is StorageActivity.ACTIVE
    )
    assert storage_activity("acm", "081C0000", {"active": True}) is StorageActivity.IDLE

    assert (
        storage_activity("acm", "082A0000", {"charging": True, "charge_level": 40})
        is StorageActivity.ACTIVE
    )
    assert (
        storage_activity("acm", "082A0000", {"charging": True, "charge_level": 50})
        is StorageActivity.IDLE
    )
    assert (
        storage_activity("acm", "082A0000", {"charging": False, "charge_level": 40})
        is StorageActivity.IDLE
    )
    assert (
        storage_activity("acm", "082A0000", {"charging": "true", "charge_level": 40})
        is StorageActivity.IDLE
    )
    assert (
        storage_activity("acm", "082A0000", {"charging": True})
        is StorageActivity.ACTIVE
    )


def test_water_storage_without_extra_energy_offers_both_modes() -> None:
    assert available_modes("acm", "082A", {}) == [
        StorageIntent.AUTO,
        StorageIntent.HEAT,
        StorageIntent.OFF,
    ]


def test_current_mode_maps_a_wire_mode_string() -> None:
    assert (
        current_mode("acm", "081C", HELKI_AUTO, {"mode": "auto"}) is StorageIntent.AUTO
    )


def test_water_auto_is_refused_in_pure_extra_energy_mode() -> None:
    pure = {"extra_nrg_conf": {"enabled": True, "mode": 0}}
    assert write_for("acm", "082A", pure, StorageIntent.AUTO) is None


def test_charging_slot_reports_equal_bounds_as_disabled() -> None:
    assert ChargingSlot(60, 120).disabled is False
    assert ChargingSlot(120, 120).disabled is True


def test_charging_slot_parses_only_well_formed_valleys() -> None:
    assert charging_slot({"v1": {"start": 60, "end": 120}}, "v1") == ChargingSlot(
        60, 120
    )
    assert charging_slot({}, "v1") is None
    assert charging_slot({"v1": "x"}, "v1") is None
    assert charging_slot({"v1": {"start": "x", "end": 120}}, "v1") is None
    assert charging_slot({"v1": {"start": -1, "end": 120}}, "v1") is None


def test_charging_days_reads_the_seven_day_mask() -> None:
    assert charging_days({"active_days": [1, 0, 1, 0, 0, 0, 0]}) == ("0", "2")
    assert charging_days({}) is None
    assert charging_days({"active_days": [1, 0]}) is None


def test_charge_level_follows_the_controller_scale() -> None:
    assert charge_level({"current_charge_per": "50"}, "081C0000") == 50
    assert charge_level({"current_charge_per": "bad"}, "081C0000") is None
    assert charge_level({"charge_level": "3"}, "08140000") == 60
    assert charge_level({"charge_level": "55"}, "08200000") == 55
    assert charge_level({}, "08200000") is None
