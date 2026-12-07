"""Schedule and clock decoding: the vendor wire's time rules.

The programme is a week of day arrays keyed "0".."6" for Sunday..Saturday; the
slot length is 24 hours divided by the array length (24 hourly slots, or 48
half-hourly). The device RTC payload carries a zero-indexed month, and the
boost end is a home-local minute of day rather than a UTC timestamp.

Everything here takes the caller's clock or timezone as an argument: the
library has no home timezone, and a consumer that renders entities passes the
instant it considers local. Malformed wire values read as ``None`` rather than
raising, because these back display properties.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta, tzinfo

from smartbox.protocol.values import parse_number_or_none, thermostat_prog_days

#: A programme day always covers a full day: slot length = 1440 / len(day).
PROG_DAY_MINUTES = 1440


def _as_int(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise TypeError
    return int(value)


def rtc_time_to_datetime(
    rtc: Mapping[str, object] | None, tz: tzinfo
) -> datetime | None:
    """Convert a device RTC payload into a datetime in ``tz``, or None.

    Wire shape: ``{"d": 27, "h": 9, "m": 55, "n": 8, "s": 24, "w": 0, "y":
    2026}``. September arrives as ``n=8``, so ``n`` is a zero-indexed month;
    a 1-indexed 12 fails to parse and reads as None. ``w`` (weekday) is not
    used: the date comes from the calendar fields.
    """
    if rtc is None:
        return None
    try:
        return datetime(
            year=_as_int(rtc["y"]),
            month=_as_int(rtc["n"]) + 1,
            day=_as_int(rtc["d"]),
            hour=_as_int(rtc["h"]),
            minute=_as_int(rtc["m"]),
            second=_as_int(rtc["s"]),
            tzinfo=tz,
        )
    except KeyError, TypeError, ValueError:
        return None


def boost_end_datetime(boost_end_min: object, now: datetime) -> datetime | None:
    """Return when a boost ends, from the home-local minute of day.

    ``boost_end_min`` is the node's local minute of day, not UTC: a 60-minute
    boost started at 13:49 CET reported 889 (14:49). The vendor's companion
    ``boost_end_day`` is the end weekday and is ignored by every client, so it
    is not an input here. The result is the next occurrence at or after
    ``now``; a malformed or out-of-range minute reads as None.
    """
    try:
        minute_of_day = _as_int(boost_end_min)
    except TypeError, ValueError:
        return None
    if not 0 <= minute_of_day < PROG_DAY_MINUTES:
        return None
    hour, minute = divmod(minute_of_day, 60)
    end = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if end < now:
        end += timedelta(days=1)
    return end


def current_prog_profile(
    prog: Mapping[str, Sequence[int]], now: datetime
) -> int | None:
    """Return the profile index the schedule asks for at local time ``now``.

    Day keys ``"0".."6"`` run Sunday..Saturday; slot length follows the array
    length. A missing day, an empty array, or an array longer than the day
    reads as None.
    """
    day = prog.get(str((now.weekday() + 1) % 7))
    if not day:
        return None
    slot_minutes = PROG_DAY_MINUTES // len(day)
    if slot_minutes < 1:
        return None
    slot = (now.hour * 60 + now.minute) // slot_minutes
    return int(day[min(slot, len(day) - 1)])


def next_prog_change(
    prog: Mapping[str, Sequence[int]], now: datetime
) -> datetime | None:
    """Return when the schedule next changes profile, or None.

    Walks slot boundaries forward from ``now`` and wraps after Saturday. The
    arithmetic is wall-clock on ``now``'s timezone, so a daylight-saving shift
    is handled best-effort; a programme that never changes reads as None.
    """
    current = current_prog_profile(prog, now)
    for day_offset in range(8):
        day = prog.get(str((now.weekday() + 1 + day_offset) % 7))
        if not day:
            continue
        slot_minutes = PROG_DAY_MINUTES // len(day)
        if slot_minutes < 1:
            continue
        day_start = (now + timedelta(days=day_offset)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        for slot, profile in enumerate(day):
            start = day_start + timedelta(minutes=slot * slot_minutes)
            if start <= now:
                continue
            if profile != current:
                return start
    return None


def _segment_minute(segment: Mapping[str, object]) -> int:
    """Return a normalized thermostat segment end minute."""
    value = parse_number_or_none(segment.get("m"))
    return int(value) if value is not None else 0


def _day_key(now: datetime) -> str:
    """Return the wire day key for ``now`` (Sunday-first)."""
    return str((now.weekday() + 1) % 7)


def _thermostat_day(
    days: Mapping[str, list[dict[str, object]]], key: str
) -> list[dict[str, object]] | None:
    day = days.get(key)
    return day or None


def thermostat_temperature_at(
    prog: Mapping[str, object], now: datetime
) -> float | None:
    """Return the thermostat temperature in force at local time ``now``.

    A day is a list of segments whose ``m`` is the segment END minute; the
    active segment is the first whose end is after ``now``. After the last
    end the last temperature stays in force until midnight. A day without
    segments falls back to the previous day's final temperature.
    """
    days = thermostat_prog_days(prog)
    if days is None:
        return None
    key = _day_key(now)
    day = _thermostat_day(days, key)
    if day is None:
        day = _thermostat_day(days, str((int(key) - 1) % 7))
    if day is None:
        return None
    segments = sorted(day, key=_segment_minute)
    minute = now.hour * 60 + now.minute
    for segment in segments:
        if _segment_minute(segment) > minute:
            return parse_number_or_none(segment.get("t"))
    return parse_number_or_none(segments[-1].get("t"))


def next_thermostat_change(
    prog: Mapping[str, object], now: datetime
) -> datetime | None:
    """Return the next thermostat segment boundary, or ``None``."""
    days = thermostat_prog_days(prog)
    if days is None:
        return None
    key = _day_key(now)
    next_key = str((int(key) + 1) % 7)
    minute = now.hour * 60 + now.minute
    tomorrow = (now + timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    candidates: list[datetime] = []
    current = _thermostat_day(days, key)
    if current is not None:
        for segment in sorted(current, key=_segment_minute):
            end = _segment_minute(segment)
            if end <= minute:
                continue
            candidates.append(
                tomorrow
                if end == PROG_DAY_MINUTES
                else now.replace(
                    hour=end // 60,
                    minute=end % 60,
                    second=0,
                    microsecond=0,
                )
            )
    following = _thermostat_day(days, next_key)
    if following is not None:
        # A new day's first segment takes force at midnight, even when its
        # first explicit end is later.
        candidates.append(tomorrow)
        for segment in sorted(following, key=_segment_minute):
            end = _segment_minute(segment)
            candidates.append(
                tomorrow + timedelta(days=1)
                if end == PROG_DAY_MINUTES
                else tomorrow.replace(hour=end // 60, minute=end % 60)
            )
    return min(candidates) if candidates else None
