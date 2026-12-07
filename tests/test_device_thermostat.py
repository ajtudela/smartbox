"""Thermostat load-type shape; the setpoint rule lives in setpoint.py."""

from __future__ import annotations

from smartbox.device import NodeFacts, thermostat_shape


def test_thermostat_shape_reads_the_load_type() -> None:
    heat = thermostat_shape(NodeFacts("thm", "0004"))
    assert heat is not None
    assert heat.load_type == "heat"
    cold = thermostat_shape(NodeFacts("thm", "0004", setup={"type": "cold"}))
    assert cold is not None
    assert cold.load_type == "cold"


def test_thermostat_shape_is_none_for_heater_surfaces_and_heaters() -> None:
    assert thermostat_shape(NodeFacts("thm", "0028")) is None
    assert thermostat_shape(NodeFacts("htr", "0002")) is None
