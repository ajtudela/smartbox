"""Boost and runback activation planning: the vendor app's request shape.

The vendor app sends a complete frame: a style (``temp_and_time``, ``runback``,
``max_temp_fixed_time``), a temperature in the node's display unit and a
duration. A missing or invalid value is refused instead of posting a partial
frame, and the controller family decides which style exists at all.

The planner reads the merged :class:`NodeFacts` projection (produced by
``session.facts`` or ``facts.with_state(state)``), so a node lost at discovery
plans the same way as a fresh one. Home Assistant owns the user's per-node
preferences; this module only consumes them, always in Celsius.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from smartbox.core.merging import boost_config
from smartbox.protocol.values import (
    BoostConfig,
    celsius_to_node_units,
    parse_number_or_none,
)

from .capabilities import NodeFacts
from .codes import product_code
from .modes import (
    boost_activation_mode,
    boost_activation_takes_parameters,
    boost_modes_available,
    boost_uses_legacy_path,
)
from .profile import (
    TEVOLVE_ATC_CODES,
    TEVOLVE_WIFI_CODES,
    boost_temperature_bounds,
    controller_limits,
)
from .settings import boost_available
from .view import DEFAULT_BOOST_TIME, NodeView

#: The vendor app's slider floors, steps and caps, in minutes.
BOOST_TIME_MIN = 60
BOOST_TIME_MAX = 1440
BOOST_TIME_STEP = 60
RUNBACK_TIME_DEFAULT = 30
RUNBACK_TIME_STEP = 30
RUNBACK_TIME_MAX = 1440
#: Storage ``/boost`` fallback temperature when neither status nor setup carries one.
_STORAGE_BOOST_DEFAULT_C = 20.0


@dataclass(frozen=True, slots=True)
class StorageBoostWrite:
    """One storage ``/boost`` write and optional post-deactivation ``/mode``."""

    on: bool
    temperature: float | None = None  # node display unit
    time_minutes: int | None = None
    units: str | None = None
    restore_mode: str | None = None


@dataclass(frozen=True, slots=True)
class FullBoostWrite:
    """One full-boost ``/boost_mode`` write."""

    active: bool
    mode: str | None = None
    temperature: float | None = None  # node display unit
    time_minutes: int | None = None


@dataclass(frozen=True, slots=True)
class LegacyBoostWrite:
    """Optional ``extra_options`` update followed by the status ``boost`` flag."""

    on: bool
    extra_options: Mapping[str, object] | None = None


#: Wire operation resolved by :func:`resolve_boost_write`.
BoostWrite = StorageBoostWrite | FullBoostWrite | LegacyBoostWrite


@dataclass(frozen=True, slots=True)
class BoostPreferences:
    """The user's per-node activation settings, in Celsius when present."""

    boost_temp_c: float | None = None
    boost_time: int | None = None
    runback_temp_c: float | None = None
    runback_time: int | None = None


@dataclass(frozen=True, slots=True)
class BoostPlan:
    """One activation request, in the node's display unit and minutes."""

    mode: str | None
    temperature: float | None
    minutes: int | None
    legacy: bool


class BoostPlanError(Exception):
    """A boost or runback activation was refused before any write.

    ``kind`` is ``boost`` or ``runback`` and ``reason`` is stable, so a
    consumer can map ``f"{kind}_{reason}"`` to its own message and pass
    ``detail`` as the placeholders.
    """

    def __init__(self, kind: str, reason: str, **detail: str) -> None:
        """Build the refusal with its translatable key parts."""
        self.kind = kind
        self.reason = reason
        self.detail = detail
        super().__init__(f"{kind} activation refused: {reason}")


def plan_boost(
    facts: NodeFacts,
    prefs: BoostPreferences | None = None,
) -> BoostPlan:
    """Resolve the boost activation for one node from its merged facts."""
    view = NodeView.from_facts(facts)
    setup = facts.setup
    status = facts.status
    pid = facts.pid
    fw = facts.fw_version
    units = view.units() or "C"
    if not boost_available(
        setup,
        node_type=facts.node_type,
        pid=pid,
        fw_version=fw,
        brand_name=facts.brand_name,
    ):
        raise BoostPlanError("boost", "unsupported")  # noqa: EM101
    legacy = boost_uses_legacy_path(pid, setup)
    mode = (
        None
        if legacy or facts.node_type == "acm"
        else boost_activation_mode(pid, setup, status)
    )

    if (
        not boost_activation_takes_parameters(pid, setup)
        and mode is None
        and facts.node_type != "acm"
    ):
        return BoostPlan(None, None, None, legacy=legacy)
    if (
        not legacy
        and mode is None
        and boost_config(setup) == BoostConfig.FULL
        and facts.node_type != "acm"
    ):
        raise BoostPlanError("boost", "mode_unavailable")  # noqa: EM101
    if mode == "max_temp_fixed_time":
        return BoostPlan(mode, None, None, legacy=False)

    limits = controller_limits(facts.node_type, pid, fw, setup)
    device_temp, device_minutes = view.boost_params()
    temperature: float | None
    if not legacy and prefs is not None and prefs.boost_temp_c is not None:
        temperature = celsius_to_node_units(prefs.boost_temp_c, units)
    else:
        temperature = device_temp
    minutes: int | None
    if not legacy and prefs is not None and prefs.boost_time is not None:
        minutes = prefs.boost_time
    else:
        minutes = _as_int(device_minutes)
    low_c, high_c = boost_temperature_bounds(limits)
    temperature = _checked_temperature(
        "boost",
        temperature,
        low=celsius_to_node_units(low_c, units),
        high=celsius_to_node_units(high_c, units),
        units=units,
    )
    minutes = _checked_minutes(
        "boost",
        minutes,
        minimum=BOOST_TIME_MIN,
        maximum=limits.boost_max_minutes,
        step=BOOST_TIME_STEP,
    )
    return BoostPlan(mode, temperature, minutes, legacy)


def plan_runback(
    facts: NodeFacts,
    prefs: BoostPreferences | None = None,
) -> BoostPlan:
    """Resolve a runback activation, which only the FULL endpoint carries."""
    view = NodeView.from_facts(facts)
    setup = facts.setup
    pid = facts.pid
    fw = facts.fw_version
    units = view.units() or "C"
    if not runback_parameters(facts):
        raise BoostPlanError("runback", "requires_full_boost")  # noqa: EM101

    limits = controller_limits(facts.node_type, pid, fw, setup)
    temperature: float | None
    if prefs is not None and prefs.runback_temp_c is not None:
        temperature = celsius_to_node_units(prefs.runback_temp_c, units)
    else:
        temperature = view.runback_params()[0]
        if temperature is None:
            # A malformed stored default is recoverable: the old planner used
            # the current setpoint rather than refusing the whole activation.
            temperature = parse_number_or_none(facts.status.get("stemp"))
    low, high = view.runback_limits()
    if low is None:
        low = celsius_to_node_units(limits.min_c, units)
    if high is None:
        high = celsius_to_node_units(limits.max_c, units)
    temperature = _checked_temperature(
        "runback", temperature, low=low, high=high, units=units
    )
    minutes = (
        prefs.runback_time
        if prefs is not None and prefs.runback_time is not None
        else RUNBACK_TIME_DEFAULT
    )
    minutes = _checked_minutes(
        "runback",
        minutes,
        minimum=RUNBACK_TIME_DEFAULT,
        maximum=runback_max_minutes(facts),
        step=RUNBACK_TIME_STEP,
    )
    return BoostPlan("runback", temperature, minutes, legacy=False)


def _storage_boost_write(
    view: NodeView,
    *,
    on: bool,
    temperature: float | None,
    time_minutes: int | None,
) -> StorageBoostWrite:
    """Resolve the storage ``/boost`` write (Helki 1C/2E) in node units."""
    state = view.state
    setup = state.setup if state is not None else {}
    status = state.status if state is not None else {}
    units = view.units() or "C"
    if not on:
        operational = setup.get("operational_mode")
        return StorageBoostWrite(
            on=False,
            restore_mode="manual" if operational == 1 else "auto",
        )
    extra = view.extra_options()
    if temperature is None:
        temperature = parse_number_or_none(status.get("stemp"))
        if temperature is None and "boost_temp" in extra:
            temperature = view.extra_temp_to_node_units(extra["boost_temp"])
        if temperature is None:
            temperature = (
                _STORAGE_BOOST_DEFAULT_C
                if units == "C"
                else celsius_to_node_units(_STORAGE_BOOST_DEFAULT_C, units)
            )
    if time_minutes is None:
        parsed_minutes = parse_number_or_none(extra.get("boost_time"))
        time_minutes = (
            int(parsed_minutes) if parsed_minutes is not None else DEFAULT_BOOST_TIME
        )
    return StorageBoostWrite(
        on=True,
        temperature=temperature,
        time_minutes=int(time_minutes),
        units=units,
    )


def resolve_boost_write(
    node_type: str,
    view: NodeView,
    on: bool,
    *,
    temperature: float | None = None,
    time_minutes: int | None = None,
    legacy: bool = False,
) -> BoostWrite:
    """Resolve a boost toggle onto the controller family's wire operation.

    ``temperature`` is in the node's display unit. Storage ``acm`` nodes use
    ``/boost`` (followed by ``/mode`` on deactivation); ``boost_config`` 3
    (FULL) uses ``/boost_mode`` unless ``legacy=True`` forces the setup+status
    path; legacy activation encodes ``extra_options.boost_temp`` in Celsius
    when ``extra_options.version >= 2`` (``docs/api-contract.md`` §5.6).
    """
    if node_type == "acm":
        return _storage_boost_write(
            view, on=on, temperature=temperature, time_minutes=time_minutes
        )
    setup = view.state.setup if view.state is not None else {}
    if boost_config(setup) == BoostConfig.FULL and not legacy:
        return FullBoostWrite(
            active=on,
            mode="temp_and_time" if on else None,
            temperature=temperature if on else None,
            time_minutes=time_minutes if on else None,
        )
    extra_options: dict[str, object] | None = None
    if on and (temperature is not None or time_minutes is not None):
        options: dict[str, object] = {}
        if temperature is not None:
            encoded = view.extra_temp_from_node_units(temperature)
            options["boost_temp"] = f"{encoded:.1f}"
        if time_minutes is not None:
            options["boost_time"] = int(time_minutes)
        extra_options = options
    return LegacyBoostWrite(on=on, extra_options=extra_options)


def runback_parameters(
    facts: NodeFacts, status: Mapping[str, object] | None = None
) -> bool:
    """Whether runback activation carries a temperature and duration.

    ``status`` overrides the facts' status for a caller that holds a fresher
    live body; the default is the merged projection.
    """
    if boost_config(facts.setup) != BoostConfig.FULL:
        return False
    code = product_code(facts.pid)
    if code not in TEVOLVE_WIFI_CODES and code not in TEVOLVE_ATC_CODES:
        return False
    effective = facts.status if status is None else status
    return "runback" in boost_modes_available(effective)


def runback_max_minutes(facts: NodeFacts) -> int:
    """Return the runback duration ceiling from the merged setup.

    The stored ``extra_options.max_runback_time`` is authoritative; a missing
    or malformed value falls back to the vendor maximum. The result never
    drops below the slider floor, so a stored cap cannot invert the range.
    """
    raw = NodeView.from_facts(facts).extra_options().get("max_runback_time")
    value = parse_number_or_none(raw)
    if value is None:
        return RUNBACK_TIME_MAX
    return max(int(value), RUNBACK_TIME_DEFAULT)


def _as_int(value: float | None) -> int | None:
    return None if value is None else int(value)


def _checked_temperature(
    kind: str,
    value: float | None,
    *,
    low: float,
    high: float,
    units: str,
) -> float:
    if value is None:
        raise BoostPlanError(kind, "parameters_required")
    if not low <= value <= high:
        raise BoostPlanError(
            kind,
            "temperature_out_of_range",
            min=f"{low:g}",
            max=f"{high:g}",
            unit="°C" if units == "C" else "°F",
        )
    return value


def _checked_minutes(
    kind: str,
    value: int | None,
    *,
    minimum: int,
    maximum: int,
    step: int,
) -> int:
    if value is None:
        raise BoostPlanError(kind, "parameters_required")
    if value < minimum or value > maximum:
        raise BoostPlanError(
            kind,
            "duration_out_of_range",
            min=str(minimum),
            max=str(maximum),
            unit="min",
        )
    if value % step:
        raise BoostPlanError(kind, "duration_step", step=str(step))
    return value
