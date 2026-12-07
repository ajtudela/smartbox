"""Storage-heater mode semantics from the 2.54.2 controller classes.

Two controller families share the ``acm`` wire type:

* HelkiStorage (1C/2E): AUTO/MANUAL/OFF/ON filtered by
  ``setup.operational_mode``, plus the legacy ``/boost`` endpoint.
* ElnurStorage (14/20/25/2A): ``factory_options.ui_mode`` selects ECOMBI,
  CLASSIC_COMBINED or CLASSIC_ACCUMULATOR. Classic accumulators write
  ``target_charge_per`` 100/0 instead of a mode.

The library returns neutral :class:`StorageIntent` values; the integration
adapter maps them to/from Home Assistant's ``HVACMode``.


Decoded from the vendor 2.54.2 bundle; see `hass-smartbox docs/api-contract.md`
(the wire record) for the provenance citations.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from smartbox.protocol.values import parse_number_or_none

from .codes import PRODUCT_CODES, code_info
from .profile import ELNUR_STORAGE_CODES, HELKI_STORAGE_CODES, product_code
from .setup import (
    UI_MODE_CLASSIC_ACCUMULATOR,
    UI_MODE_CLASSIC_COMBINED,
    UI_MODE_ECOMBI,
    SetupView,
)

_ELNUR_MODEL_ECOMBI = 0
ELNUR_MODEL_PRO = 1
_ELNUR_MODEL_E2 = 2
_ELNUR_MODEL_ARC = 3

_WATER_STORAGE_CODE = next(code for code, info in PRODUCT_CODES.items() if info.water)
WATER_READY_LEVEL = 50
WATER_FULLY_READY_LEVEL = 100
_ELNUR_STEPPED_STORAGE_CODE = next(
    code for code, info in PRODUCT_CODES.items() if info.stepped_charge
)
_EXTRA_ENERGY_MODE_USAGE = 0
_EXTRA_ENERGY_MODE_COMBINED = 1
_EXTRA_ENERGY_MODE_CONFORT = 2

_OPERATIONAL_MANUAL_OFF = 0
_OPERATIONAL_AUTO_OFF = 1
_MINUTES_PER_DAY = 1440
_DAYS_PER_WEEK = 7


class StorageIntent(StrEnum):
    """Consumer-facing neutral storage mode (the adapter maps it to HVAC)."""

    HEAT = "heat"
    AUTO = "auto"
    OFF = "off"


class StorageActivity(StrEnum):
    """Neutral storage-heater activity indicator."""

    ACTIVE = "active"
    FAN = "fan"
    IDLE = "idle"


@dataclass(frozen=True)
class StorageWrite:
    """One resolved storage-heater mode write."""

    kind: str  # "charge" | "status"
    intent: StorageIntent
    target_charge: int | None = None
    mode: str | None = None


def is_helki_storage(pid: str | None) -> bool:
    """Return True for the 1C/2E storage controller."""
    return product_code(pid) in HELKI_STORAGE_CODES


def is_elnur_storage(pid: str | None) -> bool:
    """Return True for the Elnur 14/20/25/2A storage controllers."""
    return product_code(pid) in ELNUR_STORAGE_CODES


def is_water_storage(pid: str | None) -> bool:
    """Return True for the Elnur water-storage controller (2A)."""
    info = code_info(pid)
    return bool(info and info.water)


def is_elnur_stepped_storage(pid: str | None) -> bool:
    """Return True for the stepped-charge Elnur storage controller (14)."""
    info = code_info(pid)
    return bool(info and info.stepped_charge)


def _water_extra_energy_enabled(setup: Mapping[str, object]) -> bool:
    """Whether the 2A extra-energy configuration is enabled."""
    return SetupView(setup).extra_nrg_enabled


def _water_extra_energy_mode(setup: Mapping[str, object]) -> int | None:
    """Return the 2A extra-energy mode when numeric."""
    return SetupView(setup).extra_nrg_mode


def ui_mode(setup: Mapping[str, object]) -> int | None:
    """Return ``factory_options.ui_mode`` (0/1/2) when present."""
    return SetupView(setup).ui_mode


def _extra_energy_hides_auto(pid: str | None, setup: Mapping[str, object]) -> bool:
    """E2 storage filters AUTO when extra energy is on outside CONfort."""
    info = code_info(pid)
    return (
        bool(info and info.extra_energy)
        and _water_extra_energy_enabled(setup)
        and _water_extra_energy_mode(setup) != _EXTRA_ENERGY_MODE_CONFORT
    )


_UI_MODE_OPTIONS: dict[str, tuple[tuple[str, int], ...]] = {
    "14": (
        ("Classic combined", UI_MODE_CLASSIC_COMBINED),
        ("Classic accumulator", UI_MODE_CLASSIC_ACCUMULATOR),
    ),
    "20": (
        ("Ecombi", UI_MODE_ECOMBI),
        ("Classic combined", UI_MODE_CLASSIC_COMBINED),
    ),
    "25": (
        ("Ecombi", UI_MODE_ECOMBI),
        ("Classic combined", UI_MODE_CLASSIC_COMBINED),
    ),
}


def ui_mode_options(pid: str | None) -> tuple[tuple[str, int], ...]:
    """Return the app's accepted storage UI-mode choices for this product."""
    return _UI_MODE_OPTIONS.get(product_code(pid) or "", ())


def ui_mode_available(pid: str | None, setup: Mapping[str, object]) -> bool:
    """Whether the app shows the storage UI-mode setting."""
    return bool(ui_mode_options(pid)) and ui_mode(setup) in (
        UI_MODE_CLASSIC_COMBINED,
        UI_MODE_CLASSIC_ACCUMULATOR,
    )


def operational_mode(setup: Mapping[str, object]) -> int | None:
    """Return ``setup.operational_mode`` (0 manual, 1 auto) when present."""
    return SetupView(setup).operational_mode


def classic_accumulator(pid: str | None, setup: Mapping[str, object]) -> bool:
    """Whether this Elnur unit uses the target-charge ON/OFF UI."""
    return is_elnur_storage(pid) and ui_mode(setup) == UI_MODE_CLASSIC_ACCUMULATOR


def available_modes(  # noqa: PLR0912 - one branch per controller/UI mode
    node_type: str, pid: str | None, setup: Mapping[str, object]
) -> list[StorageIntent]:
    """Return the storage modes the app exposes for this controller."""
    if node_type != "acm":
        return [StorageIntent.HEAT, StorageIntent.AUTO, StorageIntent.OFF]
    if classic_accumulator(pid, setup):
        return [StorageIntent.HEAT, StorageIntent.OFF]
    modes: list[StorageIntent] = []
    if is_elnur_storage(pid):
        if is_water_storage(pid):
            if not _water_extra_energy_enabled(setup):
                modes.extend((StorageIntent.AUTO, StorageIntent.HEAT))
            elif _water_extra_energy_mode(setup) == _EXTRA_ENERGY_MODE_USAGE:
                modes.append(StorageIntent.HEAT)
            else:
                modes.append(StorageIntent.AUTO)
        else:
            mode = ui_mode(setup)
            if mode == UI_MODE_ECOMBI:
                modes.append(StorageIntent.AUTO)
            if mode != UI_MODE_CLASSIC_ACCUMULATOR:
                modes.append(StorageIntent.HEAT)
            if _extra_energy_hides_auto(pid, setup):
                modes = [item for item in modes if item != StorageIntent.AUTO]
    else:
        op = operational_mode(setup)
        if op == _OPERATIONAL_AUTO_OFF:
            modes.append(StorageIntent.AUTO)
        modes.append(StorageIntent.HEAT)
    modes.append(StorageIntent.OFF)
    return modes or [StorageIntent.OFF]


_MODE_TO_INTENT: dict[str, StorageIntent] = {
    "manual": StorageIntent.HEAT,
    "on": StorageIntent.HEAT,
    "auto": StorageIntent.AUTO,
    "modified_auto": StorageIntent.AUTO,
    "off": StorageIntent.OFF,
}
_INTENT_TO_MODES: dict[StorageIntent, tuple[str, ...]] = {
    StorageIntent.HEAT: ("manual",),
    StorageIntent.AUTO: ("auto", "modified_auto"),
    StorageIntent.OFF: ("off",),
}


def intent_for_mode(mode: str | None) -> StorageIntent | None:
    """Map a status/setup wire mode to the neutral storage intent."""
    return _MODE_TO_INTENT.get(mode or "")


def modes_for_intent(intent: StorageIntent) -> tuple[str, ...]:
    """Return the wire modes a caller can pass for one neutral intent."""
    return _INTENT_TO_MODES.get(intent, ())


def current_mode(  # noqa: PLR0911 - one return per storage mode
    node_type: str,
    pid: str | None,
    setup: Mapping[str, object],
    status: Mapping[str, object],
) -> StorageIntent | None:
    """Return the app's current storage mode."""
    if node_type != "acm":
        return None
    if status.get("boost", False):
        return StorageIntent.HEAT
    if classic_accumulator(pid, setup):
        if status.get("mode") == "off":
            return StorageIntent.OFF
        target = status.get("target_charge_per")
        if target in (0, "0", 0.0):
            return StorageIntent.OFF
        return StorageIntent.HEAT
    mode = status.get("mode")
    if not isinstance(mode, str) or mode == "off":
        return StorageIntent.OFF
    return intent_for_mode(mode)


def write_for(  # noqa: PLR0911 - one return per mode
    node_type: str,
    pid: str | None,
    setup: Mapping[str, object],
    intent: StorageIntent,
) -> StorageWrite | None:
    """Translate one neutral mode into the storage operation the app sends."""
    if node_type != "acm":
        return None
    if classic_accumulator(pid, setup):
        if intent == StorageIntent.HEAT:
            return StorageWrite("charge", StorageIntent.HEAT, target_charge=100)
        if intent == StorageIntent.OFF:
            return StorageWrite("charge", StorageIntent.OFF, target_charge=0)
        return None
    if is_water_storage(pid) and _water_extra_energy_enabled(setup):
        if (
            intent == StorageIntent.HEAT
            and _water_extra_energy_mode(setup) != _EXTRA_ENERGY_MODE_USAGE
        ):
            return None
        if (
            intent == StorageIntent.AUTO
            and _water_extra_energy_mode(setup) == _EXTRA_ENERGY_MODE_USAGE
        ):
            return None
    if intent == StorageIntent.AUTO and _extra_energy_hides_auto(pid, setup):
        return None
    if intent == StorageIntent.HEAT:
        return StorageWrite("status", StorageIntent.HEAT, mode="manual")
    if intent == StorageIntent.AUTO:
        return StorageWrite("status", StorageIntent.AUTO, mode="auto")
    if intent == StorageIntent.OFF:
        return StorageWrite("status", StorageIntent.OFF, mode="off")
    return None


@dataclass(frozen=True, slots=True)
class ChargingSlot:
    """One storage charging valley, in minutes of the day."""

    start: int
    end: int

    @property
    def disabled(self) -> bool:
        """Whether the app renders the slot as disabled (equal bounds)."""
        return self.start == self.end


def charging_slot(conf: Mapping[str, object], key: str) -> ChargingSlot | None:
    """Return one parsed ``charging_conf`` slot, or ``None`` when malformed."""
    slot = conf.get(key)
    if not isinstance(slot, Mapping):
        return None
    start = slot.get("start")
    end = slot.get("end")
    if (
        isinstance(start, bool)
        or not isinstance(start, int)
        or isinstance(end, bool)
        or not isinstance(end, int)
        or not 0 <= start < _MINUTES_PER_DAY
        or not 0 <= end <= _MINUTES_PER_DAY
    ):
        return None
    return ChargingSlot(start=start, end=end)


def charging_days(conf: Mapping[str, object]) -> tuple[str, ...] | None:
    """Return the active day keys (Sunday-first) from ``charging_conf``."""
    days = conf.get("active_days")
    if not isinstance(days, list) or len(days) != _DAYS_PER_WEEK:
        return None
    return tuple(str(index) for index, active in enumerate(days) if active)


def charge_level(status: Mapping[str, object], pid: str | None) -> int | None:
    """Return the storage charge percentage, or ``None`` when malformed.

    Helki storage reports ``current_charge_per``; the stepped Elnur controller
    reports ``charge_level`` in 0..5 steps and the app multiplies it by 20;
    the remaining storage families report a percentage directly.
    """
    if is_helki_storage(pid):
        value = parse_number_or_none(status.get("current_charge_per"))
        return int(value) if value is not None else None
    value = parse_number_or_none(status.get("charge_level"))
    if value is None:
        return None
    if is_elnur_stepped_storage(pid):
        return int(value * 20)
    return int(value)


def storage_activity(
    node_type: str,
    pid: str | None,
    status: Mapping[str, object],
) -> StorageActivity | None:
    """Return the controller's ACTIVE indicator, or None off storage.

    The indicator follows the decoded controller class: Elnur ``14``/``20``
    inherit the base heater ``active || heating``; the Elnur fan removes ACTIVE
    and reports ``FAN`` (``venting && !heating``) and ``FAN_AND_RESISTOR``
    (``venting && heating``), with the neutral ``ACTIVE`` standing in for the
    latter; Helki ``1C``/``2E`` (and an unknown ``acm``) use ``charging``;
    water ``2A`` uses ``charging && charge_level != 50``
    (docs/api-contract.md §3.4).
    """
    if node_type != "acm":
        return None
    info = code_info(pid)
    if is_water_storage(pid):
        active = status.get("charging") is True and (
            parse_number_or_none(status.get("charge_level")) != WATER_READY_LEVEL
        )
        return StorageActivity.ACTIVE if active else StorageActivity.IDLE
    if info is not None and info.fan:
        if status.get("venting") is not True:
            activity = StorageActivity.IDLE
        elif status.get("heating") is True:
            activity = StorageActivity.ACTIVE
        else:
            activity = StorageActivity.FAN
        return activity
    if is_elnur_storage(pid):
        active = status.get("active") is True or status.get("heating") is True
        return StorageActivity.ACTIVE if active else StorageActivity.IDLE
    return (
        StorageActivity.ACTIVE
        if status.get("charging") is True
        else StorageActivity.IDLE
    )


def boost_supported(node_type: str, pid: str | None) -> bool:
    """Storage boost is the generic ``acm`` ``/boost`` path.

    The Elnur families are the controllers without BOOST; every other ``acm``
    code defaults to the Helki storage controller. A missing PID is not
    evidence of Helki storage: the switch and planner wait for the late
    version frame instead of exposing a write the Elnur families reject.
    """
    return (
        node_type == "acm"
        and product_code(pid) is not None
        and not is_elnur_storage(pid)
    )


def lock_endpoint(node_type: str) -> bool:
    """Storage lock writes use the dedicated ``/lock`` endpoint."""
    return node_type == "acm"


__all__ = [
    "UI_MODE_CLASSIC_ACCUMULATOR",
    "UI_MODE_CLASSIC_COMBINED",
    "UI_MODE_ECOMBI",
    "WATER_FULLY_READY_LEVEL",
    "WATER_READY_LEVEL",
    "ChargingSlot",
    "StorageActivity",
    "StorageIntent",
    "StorageWrite",
    "available_modes",
    "boost_supported",
    "charge_level",
    "charging_days",
    "charging_slot",
    "classic_accumulator",
    "current_mode",
    "intent_for_mode",
    "is_elnur_stepped_storage",
    "is_elnur_storage",
    "is_helki_storage",
    "is_water_storage",
    "lock_endpoint",
    "modes_for_intent",
    "operational_mode",
    "storage_activity",
    "ui_mode",
    "ui_mode_available",
    "ui_mode_options",
    "write_for",
]
