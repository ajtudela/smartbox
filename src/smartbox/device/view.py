"""Typed, read-only accessors over one node's live state.

Both adapters read the same optional, stringly typed setup fields with the same
sentinels: ``max_stemp_limit`` "0.0" means disabled, an ``extra_options``
version of 2 or more stores temperatures in Celsius even on a Fahrenheit node,
and boost/runback fall back to the vendor's defaults. The rules live here so a
consumer never re-derives them; malformed wire data reads as unknown rather
than raising, because these back display properties.

``state=None`` means the node is not in the store yet; every accessor answers
the same way it does for a missing key.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import logging
from typing import Any

from smartbox.core.merging import (
    EXTRA_OPTIONS_CELSIUS_VERSION,
    max_stemp_limit_node,
    parse_max_stemp_limit,
)
from smartbox.core.state import NodeState
from smartbox.protocol.errors import SmartboxError
from smartbox.protocol.values import (
    celsius_to_node_units,
    node_units_to_celsius,
    parse_number,
    parse_number_or_none,
)

from .capabilities import NodeFacts

_LOGGER = logging.getLogger(__name__)

#: The vendor app's boost defaults, in Celsius and minutes.
DEFAULT_BOOST_TEMP = 21.0
DEFAULT_BOOST_TIME = 60


@dataclass(frozen=True, slots=True)
class NodeView:
    """Read-only accessors over one node's live state."""

    state: NodeState | None

    @classmethod
    def from_facts(cls, facts: NodeFacts) -> NodeView:
        """Build a view over an already-merged discovery/live projection.

        ``NodeFacts.with_state`` owns the precedence rule; this constructor
        only adapts the merged slots to the accessors, so callers that hold
        facts do not rebuild the merge themselves.
        """
        return cls(
            NodeState(
                status=dict(facts.status),
                setup=dict(facts.setup.raw),
            )
        )

    def units(self) -> str | None:
        """Return the node's display unit ("C"/"F"), or None when unset.

        Reads ``status["units"]`` first and falls back to ``setup["units"]`` so
        nodes whose status slot omits ``units`` (for example, discovery-only
        snapshots) keep one unit contract across every accessor.
        """
        if self.state is None:
            return None
        for source in (self.state.status, self.state.setup):
            units = source.get("units")
            if isinstance(units, str) and units:
                return units
        return None

    def setup_bool(self, key: str) -> bool | None:
        """Return a boolean setup key, or None when absent or not a bool."""
        if self.state is None:
            return None
        value = self.state.setup.get(key)
        return value if isinstance(value, bool) else None

    def setup_float(self, key: str) -> float | None:
        """Return a stringified numeric setup key as a float.

        None when absent; malformed server data reads as unknown after a debug
        log, because the caller is a display property.
        """
        if self.state is None:
            return None
        value = self.state.setup.get(key)
        if value is None:
            return None
        try:
            return parse_number(value)
        except SmartboxError as ex:
            _LOGGER.debug("Ignoring malformed setup %r: %s", key, ex)
            return None

    def max_stemp_limit(self) -> float | None:
        """Return the setup ceiling in the node's display unit.

        The wire field is Celsius; "0.0" is the disabled sentinel.
        """
        return max_stemp_limit_node(self.state)

    def max_stemp_limit_c(self) -> float | None:
        """Return the setup ceiling in Celsius; "0.0" reads as disabled."""
        if self.state is None:
            return None
        return parse_max_stemp_limit(self.state.setup.get("max_stemp_limit"))

    def power_limit(self) -> int | None:
        """Return the node's OWN power limit, or None when unset or malformed."""
        if self.state is None:
            return None
        value = self.state.setup.get("power_limit")
        if value is None:
            return None
        number = parse_number_or_none(value)
        return None if number is None else int(number)

    def extra_options(self) -> dict[str, Any]:
        """Return the setup's ``extra_options`` object (empty when absent)."""
        if self.state is None:
            return {}
        extra = self.state.setup.get("extra_options")
        return extra if isinstance(extra, dict) else {}

    def prog_resolution(self) -> int | None:
        """Return the stored resolution enum (0 hourly, 1 half-hourly), or ``None``.

        The vendor app accepts ``prog_resolution`` at the setup root and
        ``prog_resol`` under ``factory_options``; booleans are not numbers.
        """
        if self.state is None:
            return None
        for source in (
            self.state.setup,
            self.state.setup.get("factory_options"),
        ):
            if not isinstance(source, Mapping):
                continue
            for key in ("prog_resolution", "prog_resol"):
                value = source.get(key)
                if isinstance(value, bool):
                    continue
                if isinstance(value, int):
                    return value
        return None

    def extra_temps_in_celsius(self) -> bool:
        """Whether ``extra_options`` temperatures are Celsius (version >= 2)."""
        if self.state is None:
            return False
        version = self.extra_options().get("version")
        if isinstance(version, bool) or not isinstance(version, (int, float, str)):
            return False
        parsed = parse_number_or_none(version)
        return parsed is not None and parsed >= EXTRA_OPTIONS_CELSIUS_VERSION

    def extra_temp_to_node_units(self, value: object) -> float | None:
        """Decode an ``extra_options`` temperature into the node's scale."""
        number = parse_number_or_none(value)
        if number is None:
            return None
        if self.units() == "F" and self.extra_temps_in_celsius():
            return celsius_to_node_units(number, "F")
        return number

    def extra_temp_from_node_units(self, value: float) -> float:
        """Encode a node-scale temperature for ``extra_options``."""
        if self.units() == "F" and self.extra_temps_in_celsius():
            return node_units_to_celsius(value, "F")
        return value

    def boost_params(self) -> tuple[float | None, float | None]:
        """Return ``(boost_temp, boost_time_min)`` in the node's scale."""
        extra = self.extra_options()
        units = self.units()
        if "boost_temp" in extra:
            temperature = self.extra_temp_to_node_units(extra["boost_temp"])
        else:
            temperature = float(DEFAULT_BOOST_TEMP)
            if units == "F":
                temperature = celsius_to_node_units(temperature, "F")
        minutes = parse_number_or_none(extra.get("boost_time", DEFAULT_BOOST_TIME))
        return temperature, minutes

    def runback_params(self) -> tuple[float | None, float | None]:
        """Return ``(runback_temp, runback_time_min)`` in the node's scale."""
        extra = self.extra_options()
        configured = extra.get("default_runback_temp")
        if configured is not None:
            temperature = self.extra_temp_to_node_units(configured)
        elif self.state is not None:
            temperature = parse_number_or_none(self.state.status.get("stemp"))
        else:
            temperature = None
        minutes = parse_number_or_none(extra.get("boost_time", DEFAULT_BOOST_TIME))
        return temperature, minutes

    def runback_limits(self) -> tuple[float | None, float | None]:
        """Return the runback ``(min_temp, max_temp)`` in node units."""
        if self.state is None:
            return None, None
        status = self.state.status
        extra = self.extra_options()
        min_raw = extra.get("setback_temp", self.state.setup.get("setback_temp"))
        if min_raw is not None:
            min_temp = self.extra_temp_to_node_units(min_raw)
        else:
            min_temp = parse_number_or_none(status.get("ice_temp"))
        max_raw = extra.get("max_runback_temp")
        if max_raw is not None:
            max_temp = self.extra_temp_to_node_units(max_raw)
        else:
            max_temp = parse_number_or_none(self.state.setup.get("max_runback_temp"))
        return min_temp, max_temp
