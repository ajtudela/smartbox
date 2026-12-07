"""Capture the device-capability corpus from the functions that own it today.

The corpus is the oracle for the `smartbox.device.controller` extraction: it
records what the reviewed, provenance-tagged functions answer for every product
code across a small grid of firmware versions and setup shapes. The controller
must reproduce it exactly, and the file outlives the functions when their logic
moves behind the interface.

    uv run python tools/capture_device_corpus.py

Regenerating is a deliberate act: a diff in the corpus is a behaviour change
and has to be reviewed as one.
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from smartbox.device.capabilities import (  # noqa: E402
    NodeFacts,
    check_boost,
    check_boost_mode,
    check_easy,
    check_runback,
    check_storage_lock,
)
from smartbox.device.codes import PRODUCT_CODES  # noqa: E402
from smartbox.device.control_modes import _family as _controller_family  # noqa: E402
from smartbox.device.modes import lock_kind  # noqa: E402
from smartbox.device.profile import controller_limits, resolve_profile  # noqa: E402

OUT = ROOT / "tests" / "fixtures" / "device_controller_corpus.jsonl"

FIRMWARES = ("1.6", "1.9")
SETUPS: dict[str, dict[str, Any]] = {
    "base": {},
    "full_boost": {"factory_options": {"boost_config": 3}},
    "super_lock": {"factory_options": {"super_lock_available": True}},
    "limit": {"max_stemp_limit": "28.0"},
}
#: node type per product family; a couple of htr_mod rows cover that branch.
NODE_TYPE = {"storage": "acm", "thermostat": "thm"}


def rows() -> list[dict[str, Any]]:
    """One row per reviewed answer, ready for JSONL."""
    captured: list[dict[str, Any]] = []
    for code in sorted(PRODUCT_CODES):
        family = PRODUCT_CODES[code].family
        node_types = [NODE_TYPE.get(family, "htr")]
        if family == "htr" and code in {"0D", "1D"}:
            node_types.append("htr_mod")
        for node_type in node_types:
            for fw in FIRMWARES:
                for label, setup in SETUPS.items():
                    captured.append(_row(code, node_type, fw, label, setup))
    return captured


def _row(
    code: str, node_type: str, fw: str, label: str, setup: dict[str, Any]
) -> dict[str, Any]:
    pid = "00" + code
    facts = NodeFacts(node_type, pid, fw, setup)
    boost = check_boost(facts)
    mode = check_boost_mode(facts)
    profile = resolve_profile(node_type, pid, fw, setup)
    limits = controller_limits(node_type, pid, fw, setup)
    return {
        "code": code,
        "node_type": node_type,
        "fw": fw,
        "label": label,
        "setup": setup,
        "family": _family(code, node_type),
        "boost": [boost.ok, "mode" if mode.ok else "legacy" if boost.ok else None],
        "lock": [
            lock_kind(node_type, pid, fw, setup),
            "lock" if check_storage_lock(facts).ok else "status",
        ],
        "easy": check_easy(facts).ok,
        "runback": check_runback(facts).ok,
        "step_c": limits.setpoint_step_c,
        "min_c": limits.min_c,
        "max_c": limits.max_c,
        "profile": [profile.code, profile.programme_kind],
    }


def _family(code: str, node_type: str) -> str:
    return _controller_family(code, node_type) or "unknown"


def main() -> None:
    """Write the corpus and report its size."""
    captured = rows()
    OUT.write_text(
        "\n".join(json.dumps(row, sort_keys=True) for row in captured) + "\n",
        encoding="utf-8",
    )
    print(f"{OUT.relative_to(ROOT)}: {len(captured)} rows")


if __name__ == "__main__":
    main()
