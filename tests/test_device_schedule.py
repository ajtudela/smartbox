"""Schedule and clock decoding: the expectations ported from the integration.

The integration keeps its own copies until it calls these; the cases (slot
boundaries, Sunday-first keys, the zero-indexed RTC month, the home-local boost
end) are the reviewed record of the vendor behaviour.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from smartbox.device import (
    boost_end_datetime,
    current_prog_profile,
    next_prog_change,
    next_thermostat_change,
    rtc_time_to_datetime,
    thermostat_temperature_at,
)

ZONE = ZoneInfo("Europe/Paris")


def _prog(day: int, slots: list[int]) -> dict[str, list[int]]:
    return {str(day): slots}


def test_current_profile_slot_boundaries() -> None:
    now = datetime(2023, 10, 10, 1, 30, tzinfo=ZONE)  # Tuesday
    day = _prog(2, [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12])
    assert current_prog_profile(day, now) == 1
    assert current_prog_profile(day, now.replace(minute=59, second=59)) == 1
    assert current_prog_profile(day, now.replace(hour=2, minute=0)) == 2
    assert current_prog_profile(day, now.replace(hour=23, minute=59)) == 12
    assert current_prog_profile(_prog(2, list(range(24))), now) == 1


def test_current_profile_degrades() -> None:
    now = datetime(2023, 10, 10, 1, 30, tzinfo=ZONE)
    assert current_prog_profile(_prog(0, [0]), now) is None
    assert current_prog_profile({}, now) is None
    assert current_prog_profile(_prog(2, list(range(1441))), now) is None
    assert current_prog_profile(_prog(2, []), now) is None


def test_profile_keys_are_sunday_first() -> None:
    prog = {"0": [0] * 24, "1": [1] * 24, "6": [2] * 24}
    assert current_prog_profile(prog, datetime(2026, 2, 16, 12, 0, tzinfo=ZONE)) == 1
    assert current_prog_profile(prog, datetime(2026, 2, 21, 12, 0, tzinfo=ZONE)) == 2
    assert current_prog_profile(prog, datetime(2026, 2, 22, 12, 0, tzinfo=ZONE)) == 0


def test_next_change_boundaries() -> None:
    prog = _prog(2, [1] * 12 + [2] * 12)  # Tuesday, change at 12:00
    now = datetime(2023, 10, 10, 1, 30, tzinfo=ZONE)
    assert next_prog_change(prog, now) == datetime(2023, 10, 10, 12, 0, tzinfo=ZONE)

    evening = datetime(2023, 10, 10, 13, 0, tzinfo=ZONE)
    assert next_prog_change(prog, evening) == datetime(2023, 10, 17, 0, 0, tzinfo=ZONE)
    assert next_prog_change({str(d): [1] * 24 for d in range(7)}, now) is None
    assert next_prog_change({}, now) is None


def test_rtc_months_are_zero_indexed() -> None:
    september = {"d": 27, "h": 9, "m": 55, "n": 8, "s": 24, "w": 0, "y": 2026}
    assert rtc_time_to_datetime(september, ZONE) == datetime(
        2026, 9, 27, 9, 55, 24, tzinfo=ZONE
    )
    november = {"d": 24, "h": 22, "m": 11, "n": 10, "s": 6, "w": 2, "y": 2026}
    november_dt = rtc_time_to_datetime(november, ZONE)
    assert november_dt is not None
    assert november_dt.month == 11
    december = {"d": 31, "h": 23, "m": 59, "n": 11, "s": 59, "w": 0, "y": 2026}
    december_dt = rtc_time_to_datetime(december, ZONE)
    assert december_dt is not None
    assert december_dt.month == 12
    assert rtc_time_to_datetime({**december, "n": 12}, ZONE) is None


@pytest.mark.parametrize(
    "rtc",
    [
        None,
        {},
        {"y": 2026},
        {"d": 27, "h": 9, "m": 55, "n": 13, "s": 24, "y": 2026},
        {"d": 31, "h": 9, "m": 55, "n": 1, "s": 24, "y": 2026},
        {"d": "x", "h": 9, "m": 55, "n": 8, "s": 24, "y": 2026},
    ],
)
def test_rtc_malformed_reads_as_none(rtc: dict | None) -> None:
    assert rtc_time_to_datetime(rtc, ZONE) is None


def test_boost_end_later_today() -> None:
    now = datetime(2023, 10, 10, 1, 0, tzinfo=UTC)
    assert boost_end_datetime(90, now) == datetime(2023, 10, 10, 1, 30, tzinfo=UTC)


def test_boost_end_already_passed_rolls_to_tomorrow() -> None:
    now = datetime(2023, 10, 10, 1, 0, tzinfo=UTC)
    assert boost_end_datetime(30, now) == datetime(2023, 10, 11, 0, 30, tzinfo=UTC)


def test_boost_end_exactly_now_stays_today() -> None:
    now = datetime(2023, 10, 10, 1, 0, tzinfo=UTC)
    assert boost_end_datetime(60, now) == now


def test_boost_end_is_home_local() -> None:
    now = datetime(2026, 11, 22, 13, 49, tzinfo=ZONE)
    assert boost_end_datetime(889, now) == now.replace(
        hour=14, minute=49, second=0, microsecond=0
    )
    thursday = datetime(2026, 11, 26, 15, 7, tzinfo=ZONE)
    assert boost_end_datetime(967, thursday) == thursday.replace(
        hour=16, minute=7, second=0, microsecond=0
    )
    assert boost_end_datetime(0, now) == now.replace(
        hour=0, minute=0, second=0, microsecond=0
    ) + timedelta(days=1)


@pytest.mark.parametrize("minute", ["garbage", -1, 1440, None])
def test_boost_end_malformed_reads_as_none(minute: object) -> None:
    now = datetime(2023, 10, 10, 1, 0, tzinfo=UTC)
    assert boost_end_datetime(minute, now) is None


def test_thermostat_temperature_uses_the_active_segment() -> None:
    prog = {
        "1": [
            {"m": 360, "t": 20.0},
            {"m": 1320, "t": 17.0},
        ]
    }
    monday = datetime(2026, 11, 23, 5, 0, tzinfo=UTC)
    assert thermostat_temperature_at(prog, monday) == 20.0
    assert thermostat_temperature_at(prog, monday.replace(hour=10)) == 17.0
    assert thermostat_temperature_at(prog, monday.replace(hour=23, minute=30)) == 17.0


def test_thermostat_temperature_falls_back_and_degrades() -> None:
    prog = {"0": [{"m": 60, "t": 18.0}]}
    monday = datetime(2026, 11, 23, 5, 0, tzinfo=UTC)
    assert thermostat_temperature_at(prog, monday) == 18.0  # previous day
    assert thermostat_temperature_at({}, monday) is None
    assert thermostat_temperature_at({"1": "junk"}, monday) is None


def test_next_thermostat_change_walks_today_and_tomorrow() -> None:
    prog = {
        "1": [{"m": 360, "t": 20.0}, {"m": 1440, "t": 17.0}],
        "2": [{"m": 60, "t": 19.0}],
    }
    monday = datetime(2026, 11, 23, 5, 0, tzinfo=UTC)
    assert next_thermostat_change(prog, monday) == monday.replace(hour=6)
    later = monday.replace(hour=7)
    # Tomorrow's first segment takes force at midnight, before today's 23:00.
    assert next_thermostat_change(prog, later) == (monday + timedelta(days=1)).replace(
        hour=0, minute=0
    )
    assert next_thermostat_change({}, monday) is None
    assert next_thermostat_change({"1": "junk"}, monday) is None


def test_next_change_skips_a_day_with_sub_minute_slots() -> None:
    day = [0] * 1441
    prog = {str(index): day for index in range(7)}
    now = datetime(2023, 10, 10, 1, 30, tzinfo=ZONE)
    assert next_prog_change(prog, now) is None
