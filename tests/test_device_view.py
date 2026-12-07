"""The state accessors both adapters read: sentinels, units and defaults.

These expectations came from the integration's former adapter wrappers; the
integration now calls `NodeView` directly.
"""

from __future__ import annotations

import pytest

from smartbox.core.state import NodeState
from smartbox.device import DEFAULT_BOOST_TEMP, DEFAULT_BOOST_TIME, NodeView
from smartbox.protocol.values import celsius_to_node_units


def _view(
    status: dict[str, object] | None = None, setup: dict[str, object] | None = None
) -> NodeView:
    return NodeView(NodeState(status=status or {}, setup=setup or {}))


def test_units() -> None:
    assert NodeView(None).units() is None
    assert _view({"units": "C"}).units() == "C"
    assert _view({"units": "F"}).units() == "F"
    assert _view({}, {"units": "F"}).units() == "F"
    assert _view({"units": "C"}, {"units": "F"}).units() == "C"
    assert _view({"units": 5}).units() is None
    assert _view({}).units() is None


def test_setup_bool() -> None:
    view = _view(setup={"window_mode_enabled": True})
    assert view.setup_bool("window_mode_enabled") is True
    assert view.setup_bool("true_radiant_enabled") is None
    assert NodeView(None).setup_bool("window_mode_enabled") is None


def test_setup_float_tolerates_missing_and_malformed() -> None:
    view = _view(setup={"away_offset": "2.0", "max_stemp_limit": None, "bad": "junk"})
    assert view.setup_float("away_offset") == 2.0
    assert view.setup_float("max_stemp_limit") is None
    assert view.setup_float("missing") is None
    assert view.setup_float("bad") is None
    assert NodeView(None).setup_float("away_offset") is None


def test_max_stemp_limit_reads_the_disabled_sentinel() -> None:
    assert _view(setup={"max_stemp_limit": "0.0"}).max_stemp_limit() is None
    assert _view(setup={"max_stemp_limit": 0.0}).max_stemp_limit() is None
    assert _view(setup={"max_stemp_limit": "12.5"}).max_stemp_limit() == 12.5
    assert _view(setup={}).max_stemp_limit() is None
    assert NodeView(None).max_stemp_limit() is None


def test_max_stemp_limit_converts_to_the_node_unit() -> None:
    fahrenheit = _view({"units": "F"}, {"max_stemp_limit": "12.5"})
    assert fahrenheit.max_stemp_limit() == celsius_to_node_units(12.5, "F")
    assert fahrenheit.max_stemp_limit_c() == 12.5
    setup_only = _view({}, {"units": "F", "max_stemp_limit": "12.5"})
    assert setup_only.max_stemp_limit() == celsius_to_node_units(12.5, "F")


def test_power_limit_reads_numbers_and_strings() -> None:
    assert _view(setup={"power_limit": 2000}).power_limit() == 2000
    assert _view(setup={"power_limit": "4000"}).power_limit() == 4000
    assert _view(setup={"power_limit": "0"}).power_limit() == 0
    assert _view(setup={"power_limit": "junk"}).power_limit() is None
    assert _view(setup={"power_limit": None}).power_limit() is None
    assert NodeView(None).power_limit() is None


def test_extra_options_reads_only_objects() -> None:
    options = {"version": 2, "boost_temp": 21.0}
    assert _view(setup={"extra_options": options}).extra_options() == options
    assert _view(setup={"extra_options": "junk"}).extra_options() == {}
    assert _view(setup={}).extra_options() == {}
    assert NodeView(None).extra_options() == {}


@pytest.mark.parametrize(
    ("version", "expected"),
    [
        (2, True),
        (2.0, True),
        ("2", True),
        ("2.5", True),
        (1, False),
        ("1.9", False),
        (True, False),
        (None, False),
        ("junk", False),
        (float("inf"), False),
        (float("nan"), False),
    ],
)
def test_extra_temps_in_celsius_reads_the_version(
    version: object, expected: bool
) -> None:
    view = _view(setup={"extra_options": {"version": version}})
    assert view.extra_temps_in_celsius() is expected
    assert NodeView(None).extra_temps_in_celsius() is False


def test_extra_temp_from_node_units_encodes_version_two_as_celsius() -> None:
    assert _view({"units": "C"}).extra_temp_from_node_units(21.0) == 21.0
    fahrenheit_v2 = _view({"units": "F"}, {"extra_options": {"version": 2}})
    assert fahrenheit_v2.extra_temp_from_node_units(70.0) == 21.0
    fahrenheit_legacy = _view({"units": "F"}, {"extra_options": {"version": 1}})
    assert fahrenheit_legacy.extra_temp_from_node_units(70.0) == 70.0
    assert NodeView(None).extra_temp_from_node_units(21.0) == 21.0


def test_boost_params_fall_back_to_the_shared_defaults() -> None:
    assert _view().boost_params() == (DEFAULT_BOOST_TEMP, float(DEFAULT_BOOST_TIME))
    fahrenheit = _view({"units": "F"})
    assert fahrenheit.boost_params() == (
        celsius_to_node_units(DEFAULT_BOOST_TEMP, "F"),
        float(DEFAULT_BOOST_TIME),
    )


def test_boost_params_tolerate_malformed_wire_values() -> None:
    view = _view(setup={"extra_options": {"boost_temp": "junk", "boost_time": "junk"}})
    assert view.boost_params() == (None, None)


def test_boost_temp_converts_celsius_extra_options_to_node_units() -> None:
    view = _view(
        {"units": "F"},
        {"extra_options": {"version": 2, "boost_temp": 21.0, "boost_time": 90}},
    )
    assert view.boost_params() == (celsius_to_node_units(21.0, "F"), 90.0)


def test_runback_params_fall_back_to_status_and_defaults() -> None:
    assert _view({"stemp": "19.0"}).runback_params() == (
        19.0,
        float(DEFAULT_BOOST_TIME),
    )
    assert NodeView(None).runback_params() == (None, float(DEFAULT_BOOST_TIME))


def test_runback_params_read_extra_options_and_tolerate_malformed() -> None:
    configured = _view(
        setup={"extra_options": {"default_runback_temp": "21.5", "boost_time": 45}}
    )
    assert configured.runback_params() == (21.5, 45.0)
    malformed = _view({"stemp": "junk"}, {"extra_options": {"boost_time": "junk"}})
    assert malformed.runback_params() == (None, None)


def test_runback_limits_prefer_extra_options_then_setup() -> None:
    configured = _view(
        {"ice_temp": "7.0"},
        {
            "extra_options": {"setback_temp": "12.0", "max_runback_temp": "25.0"},
            "max_runback_temp": "30.0",
        },
    )
    assert configured.runback_limits() == (12.0, 25.0)
    fallback = _view({"ice_temp": "7.0"}, {"max_runback_temp": "30.0"})
    assert fallback.runback_limits() == (7.0, 30.0)


def test_runback_limits_tolerate_malformed_wire_values() -> None:
    malformed = _view({"ice_temp": "junk"}, {"max_runback_temp": "junk"})
    assert malformed.runback_limits() == (None, None)
    assert NodeView(None).runback_limits() == (None, None)


def test_prog_resolution_reads_root_and_factory_options() -> None:
    assert NodeView(NodeState(setup={"prog_resolution": 1})).prog_resolution() == 1
    assert (
        NodeView(
            NodeState(setup={"factory_options": {"prog_resol": 0}})
        ).prog_resolution()
        == 0
    )
    assert (
        NodeView(NodeState(setup={"prog_resolution": True})).prog_resolution() is None
    )
    assert NodeView(NodeState(setup={"prog_resolution": "1"})).prog_resolution() is None
    assert NodeView(None).prog_resolution() is None


def test_max_stemp_limit_in_celsius_needs_a_state() -> None:
    assert NodeView(None).max_stemp_limit_c() is None
