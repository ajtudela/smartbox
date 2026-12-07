"""Target temperature and the htr_mod setpoint policy.

Two wire facts every consumer needs and each was re-deriving: what the target
temperature is right now (boost owns it before the mode, htr_mod reports the
device's selected profile, AUTO falls back to the programme slot), and where a
requested setpoint lands (the policy's grid, the comfort/eco split, the range
the hardware accepts).

The vendor app's ``getAutoModeTemp`` and its setpoint builder are the source;
the arithmetic here is theirs, with the clock passed in rather than read.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
import math

from smartbox.protocol.values import (
    bounded_repr,
    celsius_to_node_units,
    parse_number_or_none,
)

from .profile import (
    HEATER_SURFACE_THM_CODES,
    HtrModPolicy,
    htr_mod_policy,
    is_htr_mod_node,
    wire_profile,
)
from .schedule import current_prog_profile


@dataclass(frozen=True, slots=True)
class SetpointWrite:
    """A plain ``{stemp, units}`` setpoint in the node's display scale."""

    units: str


@dataclass(frozen=True, slots=True)
class AutoOverrideWrite:
    """The app-shaped modified_auto override, in the node's display scale."""

    units: str


@dataclass(frozen=True, slots=True)
class HtrModWrite:
    """An htr_mod status change; ``None`` keys are left untouched."""

    on: bool | None = None
    mode: str | None = None
    selected_temp: str | None = None
    comfort_temp: float | None = None
    eco_offset: str | None = None
    units: str | None = None


@dataclass(frozen=True, slots=True)
class ModeWrite:
    """A plain status-mode change."""

    mode: str


#: What a setpoint request resolves to on the wire.
SetpointPlan = SetpointWrite | AutoOverrideWrite | HtrModWrite
#: What a mode request resolves to on the wire.
ModePlan = ModeWrite | HtrModWrite

#: Programme slot index -> the profile it selects.
_PROG_PROFILE_NAMES = ("off", "ice", "eco", "comfort")


def target_temperature(
    node_type: str,
    status: Mapping[str, object],
    prog: Mapping[str, Sequence[int]] | None = None,
    model_code: str | None = None,
    *,
    now: datetime | None = None,
) -> float | None:
    """Return the node's target temperature, or None when it has none.

    A node that is off reports None even though the wire keeps the previous
    value: the off check mirrors the mode, not ``stemp``. Boost owns the target
    before the mode is read (the wire keeps the pre-boost mode). Storage reports
    None while off, and htr_mod reports the device's own ``selected_temp``
    profile, falling back to the programme slot at ``now``.

    ``now`` defaults to the local wall clock and only matters for that htr_mod
    fallback; pass it when the caller has a clock of its own.
    """
    if _is_htr_mod(node_type, model_code):
        return _htr_mod_target(status, prog, now)
    if status.get("boost", False):
        return parse_number_or_none(status.get("stemp"))
    if node_type == "acm":
        # Storage telemetry has no stemp on the classic/accumulator families;
        # a storage target is the charge level, exposed separately.
        if status.get("mode") == "off":
            return None
        return parse_number_or_none(status.get("stemp"))
    if status.get("mode") == "off":
        return None
    if "stemp" not in status:
        missing = "stemp"
        raise KeyError(missing)
    return parse_number_or_none(status["stemp"])


def htr_mod_setpoint_limits(
    status: Mapping[str, object], policy: HtrModPolicy
) -> tuple[float, float] | None:
    """Return the editable setpoint range for the selected profile.

    Comfort and eco share the union of both ranges, so the 18 C boundary is
    crossable from either one; ice is the slot's own fixed temperature; off
    advertises the range a setpoint may enter from. The bounds are converted
    into the node's unit, on the whole-degree grid a Fahrenheit wire stores.
    """
    units = status.get("units")
    fahrenheit = units == "F"

    def as_node(celsius: float) -> float:
        if not fahrenheit:
            return celsius
        value = celsius_to_node_units(celsius, "F")
        return float(math.floor(value + 0.5))

    selected = status.get("selected_temp")
    if status.get("mode") == "auto":
        return as_node(policy.global_min_c), as_node(policy.comfort_c[1])
    if selected in ("comfort", "eco", "off"):
        return as_node(policy.eco_min_c), as_node(policy.comfort_c[1])
    if selected == "ice":
        try:
            ice = float(status["ice_temp"])  # type: ignore[arg-type]
        except KeyError, TypeError, ValueError:
            return None
        return ice, ice
    return None


def _htr_mod_temperature_write(
    status: Mapping[str, object], temp: float, policy: HtrModPolicy
) -> HtrModWrite:
    """Compose a manual htr_mod setpoint the way the app's builder does."""
    target = snap_to_grid(temp, policy.step_c)
    low, high = policy.eco_min_c, policy.comfort_c[1]
    if not low <= target <= high:
        msg = (
            f"Can't place an htr_mod setpoint of {target:g} C: the hardware"
            f" policy accepts {low:g}-{high:g} C"
        )
        raise ValueError(msg)
    if target > policy.eco_max_c:
        return HtrModWrite(
            on=True,
            mode="manual",
            selected_temp="comfort",
            comfort_temp=target,
            eco_offset=_optional_text_field(status, "eco_offset"),
            units=_text_field(status, "units"),
        )
    comfort, offset = eco_split(
        int(target), _number_field(status, "comfort_temp"), policy
    )
    return HtrModWrite(
        on=True,
        mode="manual",
        selected_temp="eco",
        comfort_temp=float(comfort),
        eco_offset=f"{offset:.1f}",
        units=_text_field(status, "units"),
    )


def _model_code(model_code: str | None) -> str | None:
    return model_code.strip().upper() if model_code else None


def _is_htr_mod(node_type: str, model_code: str | None) -> bool:
    return is_htr_mod_node(_model_code(model_code), node_type)


def _require(status: Mapping[str, object], key: str) -> object:
    if key not in status:
        raise KeyError(key)
    return status[key]


def _number_field(status: Mapping[str, object], key: str) -> float:
    value = _require(status, key)
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise KeyError(key)
    return float(value)


def _text_field(status: Mapping[str, object], key: str) -> str:
    value = _require(status, key)
    if not isinstance(value, str):
        raise KeyError(key)
    return value


def _optional_text_field(status: Mapping[str, object], key: str) -> str | None:
    value = _require(status, key)
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    raise KeyError(key)


def plan_setpoint_write(
    node_type: str,
    status: Mapping[str, object],
    temp: float,
    setup: Mapping[str, object] | None = None,
    model_code: str | None = None,
) -> SetpointPlan:
    """Resolve a target-temperature request onto its wire operation.

    ``temp`` is in the node's display unit (``status["units"]``). htr_mod
    controllers carry the profiles in status instead of a plain ``stemp``; a
    setpoint there becomes a manual comfort or eco placement. A plain heater
    inside its running programme engages the app's ``modified_auto`` override
    when the setup advertises one. Everything else is the ordinary
    ``{stemp, units}`` write. ``model_code`` is the decoded product code, so
    callers holding a full PID must pass ``product_code(pid)``.
    """
    units = _text_field(status, "units")
    if _is_htr_mod(node_type, model_code):
        policy = htr_mod_policy(_model_code(model_code))
        selected = _require(status, "selected_temp")
        if (
            policy is not None
            and units == "C"
            and selected in ("comfort", "eco", "off")
        ):
            return _htr_mod_temperature_write(status, temp, policy)
        if selected in ("comfort", "off"):
            target_temp = temp
        elif selected == "eco":
            target_temp = temp + _number_field(status, "eco_offset")
        elif selected == "ice":
            msg = "Can't set temperature for htr_mod devices when ice mode is selected"
            raise ValueError(msg)
        else:
            msg = f"Unexpected 'selected_temp' value {bounded_repr(selected)} found for {node_type}"
            raise KeyError(msg)
        return HtrModWrite(
            on=True,
            mode="manual",
            selected_temp="comfort" if selected == "off" else str(selected),
            comfort_temp=target_temp,
            eco_offset=_optional_text_field(status, "eco_offset"),
            units=_text_field(status, "units"),
        )
    is_thermostat = node_type == "thm" and (
        _model_code(model_code) not in HEATER_SURFACE_THM_CODES
    )
    if (
        not is_thermostat
        and setup is not None
        and "modified_auto_span" in setup
        and status.get("mode") == "auto"
    ):
        # A thermostat's controller deletes modified_auto before sending: its
        # setpoint is always the plain {stemp, units} body, even when the setup
        # carries an htr-derived modified_auto_span.
        return AutoOverrideWrite(units=units)
    return SetpointWrite(units=units)


def plan_profile_write(profile: str) -> HtrModWrite:
    """Resolve a neutral profile request onto the htr_mod status body."""
    wire = wire_profile(profile)
    if wire is None:
        msg = f"Unknown profile {profile!r}"
        raise ValueError(msg)
    if wire == "off":
        return HtrModWrite(on=False)
    return HtrModWrite(on=True, mode="manual", selected_temp=wire)


def plan_mode_write(
    node_type: str,
    status: Mapping[str, object],
    mode: str,
    model_code: str | None = None,
) -> ModePlan:
    """Resolve an off/auto/manual mode request onto its wire operation.

    htr_mod controllers take the mode plus the selected profile in one status
    body; a manual request keeps the current comfort/eco/ice selection.
    """
    if _is_htr_mod(node_type, model_code):
        if mode == "off":
            return HtrModWrite(on=False)
        if mode in ("manual", "heat"):
            selected = _require(status, "selected_temp")
            return HtrModWrite(
                on=True,
                mode="manual",
                selected_temp="comfort" if selected == "off" else str(selected),
            )
        if mode == "auto":
            return HtrModWrite(on=True, mode="auto")
        if mode in ("self_learn", "presence"):
            return HtrModWrite(on=True, mode=mode)
        msg = f"Unsupported mode {mode}"
        raise ValueError(msg)
    if mode in ("off", "manual", "heat", "auto"):
        return ModeWrite(mode="manual" if mode == "heat" else mode)
    msg = f"Unsupported mode {mode}"
    raise ValueError(msg)


def is_node_off(
    node_type: str,
    status: Mapping[str, object],
    model_code: str | None = None,
) -> bool:
    """Whether a status body reports the node as off.

    The generic mode is ``off``; htr_mod controllers are also off when their
    ``on`` flag is false or their manual profile is ``selected_temp: off``.
    """
    if status.get("mode") == "off":
        return True
    if not _is_htr_mod(node_type, model_code):
        return False
    if status.get("on") is False:
        return True
    return status.get("mode") == "manual" and status.get("selected_temp") == "off"


def snap_to_grid(temp: float, step: float) -> float:
    """Snap a setpoint to the policy's grid, half up."""
    return math.floor(temp / step + 0.5) * step


def eco_split(target: int, comfort: float, policy: HtrModPolicy) -> tuple[int, int]:
    """Return Celsius ``(comfort_temp, eco_offset)`` that place eco at ``target``.

    Both ``target`` and ``comfort`` are Celsius, matching ``policy``. The
    offset ladder is integral, so the stored comfort snaps to a whole degree
    before the walk; the app compares the raw value and fails to fit an
    off-grid one.
    """
    low, high = policy.offset_c
    start = min(
        max(math.floor(comfort + 0.5), int(policy.comfort_c[0])),
        int(policy.comfort_c[1]),
    )
    offset = start - target
    if offset < low:
        return target + low, low
    if offset > high:
        return target + high, high
    return start, offset


def _profile_temperature(status: Mapping[str, object], profile: str) -> float | None:
    if profile == "off":
        return None
    if profile == "ice":
        return parse_number_or_none(status.get("ice_temp"))
    comfort = parse_number_or_none(status.get("comfort_temp"))
    if profile == "eco":
        offset = parse_number_or_none(status.get("eco_offset"))
        if comfort is None or offset is None:
            return None
        return comfort - offset
    return comfort


def _htr_mod_target(
    status: Mapping[str, object],
    prog: Mapping[str, Sequence[int]] | None,
    now: datetime | None,
) -> float | None:
    if is_node_off("htr_mod", status):
        return None
    selected = status.get("selected_temp")
    if selected in ("comfort", "eco", "ice"):
        return _profile_temperature(status, str(selected))
    if selected == "off":
        return None
    if status.get("mode") == "auto" and prog is not None:
        index = current_prog_profile(prog, now or datetime.now().astimezone())
        if index is not None and 0 <= index < len(_PROG_PROFILE_NAMES):
            return _profile_temperature(status, _PROG_PROFILE_NAMES[index])
    if selected is None:
        missing = "selected_temp"
        raise KeyError(missing)
    msg = f"unexpected selected_temp {bounded_repr(selected)}"
    raise KeyError(msg)
