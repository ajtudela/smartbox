"""The controller interface must reproduce the reviewed capability corpus.

The corpus was captured from the provenance-tagged functions before the
interface existed (``tools/capture_device_corpus.py``). It is the behavioural
pin for the extraction: a diff here is a capability change, not a refactor.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from smartbox.device import (
    BoostOptions,
    LockShape,
    LockState,
    NodeFacts,
    Reason,
    StorageShape,
    controller_for,
)
from smartbox.device.capabilities import check_easy, check_runback

CORPUS = Path(__file__).parent / "fixtures" / "device_controller_corpus.jsonl"


def _corpus() -> list[dict[str, object]]:
    return [
        json.loads(line)
        for line in CORPUS.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


CASES = _corpus()
IDS = [f"{row['code']}-{row['node_type']}-{row['fw']}-{row['label']}" for row in CASES]


@pytest.mark.parametrize("row", CASES, ids=IDS)
def test_controller_reproduces_the_reviewed_corpus(row: dict[str, object]) -> None:
    facts = NodeFacts(
        str(row["node_type"]),
        "00" + str(row["code"]),
        str(row["fw"]),
        row["setup"],  # type: ignore[arg-type]
    )
    controller = controller_for(facts)
    capabilities = controller.capabilities(facts)

    assert controller.family == row["family"]
    assert [capabilities.boost.available, capabilities.boost.path] == row["boost"]
    assert [capabilities.lock.kind, capabilities.lock.endpoint] == row["lock"]
    assert check_easy(facts).ok is row["easy"]
    assert check_runback(facts).ok is row["runback"]
    assert capabilities.profile.limits.setpoint_step_c == row["step_c"]
    assert capabilities.profile.limits.min_c == row["min_c"]
    assert capabilities.profile.limits.max_c == row["max_c"]
    assert [
        capabilities.profile.code,
        capabilities.profile.programme_kind,
    ] == row["profile"]


def _options(
    node_type: str,
    pid: str,
    setup: dict[str, object],
    status: dict[str, object],
) -> BoostOptions:
    facts = NodeFacts(node_type, pid, "1.9", setup)
    return controller_for(facts).boost_options(facts, status)


def test_boost_options_match_the_adapter_gates() -> None:
    """The presenter's rules reproduce the integration's former composition."""
    setup: dict[str, object] = {"factory_options": {"boost_config": 3}}
    temp: dict[str, object] = {"boost_modes_available": ["temp_and_time"]}
    fixed: dict[str, object] = {"boost_modes_available": ["max_temp_fixed_time"]}
    both: dict[str, object] = {"boost_modes_available": ["temp_and_time", "runback"]}
    none: dict[str, object] = {"boost_modes_available": []}

    temp_mode = _options("htr", "0134", setup, temp)
    assert temp_mode.activation_mode == "temp_and_time"
    assert temp_mode.modes == ("temp_and_time",)
    assert temp_mode.params_editable is False
    assert temp_mode.params is True
    assert temp_mode.runback_params is False
    assert temp_mode.path == "mode"
    assert temp_mode.legacy is False

    fixed_mode = _options("htr", "0134", setup, fixed)
    assert fixed_mode.activation_mode == "max_temp_fixed_time"
    assert fixed_mode.params is False

    assert _options("htr", "0134", setup, none).activation_mode is None
    assert _options("htr", "011D", setup, none).activation_mode == (
        "max_temp_fixed_time"
    )
    assert _options("acm", "081C", setup, none).activation_mode is None
    assert _options("acm", "082E", setup, none).activation_mode is None
    assert _options("acm", "0114", setup, none).params is False

    assert _options("htr", "0134", setup, both).runback_params is True
    assert _options("htr", "0134", setup, temp).runback_params is False
    assert _options("htr", "011A", setup, none).legacy is True


def test_boost_options_keep_the_legacy_slider_rule() -> None:
    legacy: dict[str, object] = {"factory_options": {"boost_config": 2}}
    options = _options("htr", "0132", legacy, {})
    assert options.path == "legacy"
    assert options.legacy is False
    assert options.activation_mode is None
    assert options.params_editable is True
    assert options.params is True


def _storage(node_type: str, pid: str, setup: dict[str, object]) -> StorageShape:
    facts = NodeFacts(node_type, pid, "1.9", setup)
    return controller_for(facts).capabilities(facts).storage


def test_storage_shape_carries_the_adapter_facts() -> None:
    water = _storage("acm", "002A", {})
    assert water.water is True
    assert water.helki is False
    assert water.ready_level == 50
    assert water.full_level == 100

    helki = _storage("acm", "001C", {})
    assert helki.helki is True
    assert helki.water is False

    stepped = _storage("acm", "0014", {})
    assert stepped.elnur is True
    assert stepped.stepped is True

    classic = _storage("acm", "0014", {"factory_options": {"ui_mode": 2}})
    assert classic.classic_accumulator is True
    assert classic.ui_mode == 2
    assert classic.ui_modes


def test_family_follows_the_vendor_factory() -> None:
    assert controller_for(NodeFacts("htr", "000D", "1.9")).family == "htr"
    assert controller_for(NodeFacts("htr_mod", "000D", "1.9")).family == "htr"
    assert controller_for(NodeFacts("acm", "001C", "1.9")).family == "storage"
    assert controller_for(NodeFacts("thm", "0004", "1.9")).family == "thermostat"
    assert controller_for(NodeFacts("pmo", "0000", "1.9")).family == "unknown"


def test_lock_payload_follows_the_shape() -> None:
    assert LockShape("bool", "status").payload(on=True) is True
    assert LockShape("bool", "status").payload(on=False) is False
    assert LockShape("int", "status").payload(on=True) == 1
    assert LockShape("int", "status").payload(on=False) == 0


def test_unknown_node_types_still_answer() -> None:
    facts = NodeFacts("pmo", "0000", "1.9")
    controller = controller_for(facts)
    capabilities = controller.capabilities(facts)
    assert controller.family == "unknown"
    assert capabilities.boost.available is False


def test_a_refusal_carries_its_reason() -> None:
    """The aggregate explains a disabled control, not just that it is off."""
    relay = NodeFacts("htr", "000D", "1.9")
    relay_caps = controller_for(relay).capabilities(relay)
    assert relay_caps.boost.available is False
    assert relay_caps.boost.check.reason is Reason.NOT_AVAILABLE

    storage = NodeFacts("acm", "001C", "1.9")
    storage_caps = controller_for(storage).capabilities(storage)
    assert storage_caps.boost.available is True
    assert storage_caps.boost.path == "legacy"


def test_lock_shape_decodes_the_integer_wire_states() -> None:
    shape = LockShape("int", "status")
    assert shape.decode("0") is LockState.OFF
    assert shape.decode("1") is LockState.LOCAL
    assert shape.decode("2") is LockState.REMOTE
    assert shape.decode("3") is None
    assert shape.decode("1.5") is None
    assert shape.decode("bad") is None
    boolean = LockShape("bool", "status")
    assert boolean.decode(value=True) is True
    assert boolean.decode("true") is None
