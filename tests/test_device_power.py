"""Controller power readings from one status body."""

from __future__ import annotations

from smartbox.device import NodeFacts, power_reading


def test_htr_mod_power_uses_the_configured_rating_while_active() -> None:
    facts = NodeFacts(
        "htr_mod", "00FF", setup={"power": "1500"}, status={"active": True}
    )
    assert power_reading(facts) == 1500.0
    assert (
        power_reading(
            NodeFacts(
                "htr_mod", "00FF", setup={"power": "1500"}, status={"heating": True}
            )
        )
        == 1500.0
    )
    assert (
        power_reading(NodeFacts("htr_mod", "00FF", setup={"power": "1500"}, status={}))
        == 0.0
    )


def test_storage_reports_the_status_reading_even_idle() -> None:
    assert power_reading(NodeFacts("acm", "0014", status={"power": "800"})) == 800.0
    assert power_reading(NodeFacts("acm", "0014", status={})) == 0.0
    assert power_reading(NodeFacts("acm", "0014", status={"power": "junk"})) is None


def test_base_heater_requires_a_synced_active_body() -> None:
    assert (
        power_reading(
            NodeFacts(
                "htr",
                "0002",
                status={"sync_status": "ok", "active": True, "power": "900"},
            )
        )
        == 900.0
    )
    assert (
        power_reading(
            NodeFacts("htr", "0002", status={"sync_status": "ok", "active": True})
        )
        == 0.0
    )
    assert (
        power_reading(
            NodeFacts(
                "htr",
                "0002",
                status={"sync_status": "ok", "active": False, "power": "900"},
            )
        )
        == 0.0
    )
    assert (
        power_reading(
            NodeFacts(
                "htr",
                "0002",
                status={"sync_status": "lost", "active": True, "power": "900"},
            )
        )
        == 0.0
    )
