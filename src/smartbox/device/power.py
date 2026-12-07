"""Controller-class power readings from one status body.

The vendor controllers do not share one ``getPower()`` implementation:
``HaverlandHtrModController`` reports the configured rated power while active,
storage reports the status reading even while idle, and the base electric
heater requires a synced active body. The rule lives here so the HA adapter,
the CLI and the app read the same value.
"""

from __future__ import annotations

from smartbox.protocol.values import parse_number_or_none

from .capabilities import NodeFacts


def power_reading(facts: NodeFacts) -> float | None:
    """Return the controller's current power reading, or ``None`` if malformed.

    PMO nodes have no status power; their entity polls the separate power
    endpoint and does not call this helper.
    """
    status = facts.status
    if facts.is_htr_mod:
        if status.get("active") or status.get("heating"):
            return parse_number_or_none(facts.setup.power)
        return 0.0
    if facts.node_type == "acm":
        return parse_number_or_none(status.get("power")) if "power" in status else 0.0
    if status.get("sync_status") == "ok" and status.get("active") is True:
        if "power" not in status:
            return 0.0
        return parse_number_or_none(status.get("power"))
    return 0.0


__all__ = ["power_reading"]
