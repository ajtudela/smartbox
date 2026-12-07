"""Thermostat-controller shape and setpoint behavior.

A thermostat is not a heater: its ``setup.type`` selects heating or cooling,
and its setpoint POST is the plain ``{stemp, units}`` body because the
controller deletes ``mode: modified_auto`` before sending. The HA adapter
keeps the HVAC enum mapping; the device half lives here.
"""

from __future__ import annotations

from dataclasses import dataclass

from .capabilities import NodeFacts
from .profile import is_thermostat_surface


@dataclass(frozen=True, slots=True)
class ThermostatShape:
    """The thermostat's load type."""

    load_type: str  # "heat" | "cold"


def thermostat_shape(facts: NodeFacts) -> ThermostatShape | None:
    """Return the thermostat shape for a thermostat surface, else ``None``."""
    if not is_thermostat_surface(facts.node_type, facts.pid):
        return None
    value = facts.setup.raw.get("type")
    load_type = "cold" if isinstance(value, str) and value.lower() == "cold" else "heat"
    return ThermostatShape(load_type=load_type)


__all__ = ["ThermostatShape", "thermostat_shape"]
