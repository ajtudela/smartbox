"""`parse_path` reads the two wire spellings a viewer groups frames by."""

from __future__ import annotations

import pytest

from smartbox.protocol.paths import NodeRef, ParsedPath, node_path, parse_path


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        # REST reads and writes carry the device in the path.
        (
            "devs/abc123/htr/0/status",
            ParsedPath("abc123", "htr", "0", "status"),
        ),
        (
            "devs/abc123/htr_mod/2/setup",
            ParsedPath("abc123", "htr_mod", "2", "setup"),
        ),
        (
            "devs/abc123/htr/0/boost_mode",
            ParsedPath("abc123", "htr", "0", "boost_mode"),
        ),
        # Socket events carry the device in the envelope.
        ("/htr/0/status", ParsedPath(None, "htr", "0", "status")),
        ("/acm/1/prog", ParsedPath(None, "acm", "1", "prog")),
        # Leaves the viewer does not address stay box-level.
        ("/htr/0/boost_mode", ParsedPath(managed="htr/0/boost_mode")),
        ("/htr_system/power_limit", ParsedPath(managed="htr_system/power_limit")),
        ("/mgr/nodes", ParsedPath(managed="mgr/nodes")),
        ("/connected", ParsedPath(managed="connected")),
        # Management records are stored without a leading slash.
        ("htr_system/setup", ParsedPath(managed="htr_system/setup")),
        ("mgr/away_status", ParsedPath(managed="mgr/away_status")),
        (None, ParsedPath()),
        ("", ParsedPath()),
    ],
)
def test_parse_path_table(path: str | None, expected: ParsedPath) -> None:
    assert parse_path(path) == expected


def test_slot_is_the_addressed_leaf() -> None:
    assert parse_path("/htr/0/status").slot == "status"
    assert parse_path("devs/d1/htr/0/setup").slot == "setup"
    assert parse_path("devs/d1/htr/0/boost_mode").slot is None
    assert parse_path("/mgr/nodes").slot is None


def test_node_path_round_trips() -> None:
    built = node_path("dev 1", NodeRef("htr", "0"), "status")
    assert built == "devs/dev%201/htr/0/status"

    parsed = parse_path(built)
    assert (parsed.dev_id, parsed.node_type, parsed.addr) == ("dev%201", "htr", "0")
    assert parsed.slot == "status"
