"""Pure helpers for heatapp switching times (no Home Assistant imports).

The base station returns 21 entries: 7 weekdays (Monday first) with 3 slots
each. A used slot is ``{"from": "06:00", "to": "22:00", "type": "H"}``, an unused
one is ``None``. Every slot is a time with a day temperature, the night
temperature applies in between. The type tells which one: ``H`` is the normal day
temperature, ``L`` the second one that some base stations offer.
"""

from __future__ import annotations

from itertools import pairwise
from typing import Any, NamedTuple

WEEKDAYS = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)
SLOTS_PER_DAY = 3
END_OF_DAY = 24 * 60

DAY = "H"
SECOND_DAY = "L"


class Phase(NamedTuple):
    """A time with the day temperature, in minutes since midnight."""

    start: int
    end: int
    type: str = DAY


# The sorted phases of all seven weekdays
type Week = list[list[Phase]]


def _minutes(text: str) -> int:
    hours, minutes = text.split(":")[:2]
    return int(hours) * 60 + int(minutes)


def _text(minutes: int) -> str:
    return f"{minutes // 60:02}:{minutes % 60:02}"


def parse_week(switchingtimes: list[Any] | None) -> Week | None:
    """Return the phases of all weekdays, or None if there are none at all.

    What the base station does with a completely empty week is not known.
    """
    week: Week = [[] for _ in WEEKDAYS]
    try:
        for index, slot in enumerate(switchingtimes or []):
            if slot and slot["from"] and slot["to"]:
                end = _minutes(slot["to"]) or END_OF_DAY
                phase = Phase(_minutes(slot["from"]), end, slot.get("type") or DAY)
                week[index // SLOTS_PER_DAY].append(phase)
    except AttributeError, IndexError, KeyError, TypeError, ValueError:
        return None
    # Some base stations return the same phase twice for "always day".
    return [sorted(set(day)) for day in week] if any(week) else None


def format_week(week: Week) -> dict[str, str]:
    """Return the parameters for /api/room/switchingtimes/set2, like the app."""
    slots: list[Phase | None] = []
    for day in week:
        slots += [*day, *[None] * (SLOTS_PER_DAY - len(day))]
    return {
        "from": ",".join(_text(slot.start) if slot else "" for slot in slots),
        "to": ",".join(
            f"{slot.end // 60}:{slot.end % 60:02}" if slot else "" for slot in slots
        ),
        "type": ",".join(slot.type if slot else "" for slot in slots),
    }


def week_to_dict(week: Week | None) -> dict[str, list[dict[str, str]]]:
    """Return a readable schedule by weekday."""
    return {
        name: [
            {"from": _text(phase.start), "to": _text(phase.end)}
            | ({} if phase.type == DAY else {"type": phase.type})
            for phase in day
        ]
        for name, day in zip(WEEKDAYS, week or [[]] * len(WEEKDAYS), strict=True)
    }


def check_day(phases: list[Phase]) -> list[Phase]:
    """Return the phases of a day in order. Raise ValueError if they do not fit."""
    day = sorted(phases)
    if len(day) > SLOTS_PER_DAY:
        raise ValueError(f"a day has at most {SLOTS_PER_DAY} phases")
    if any(phase.start >= phase.end for phase in day):
        raise ValueError("a phase has to end after it starts")
    if any(a.end > b.start for a, b in pairwise(day)):
        raise ValueError("phases must not overlap")
    return day


def day_window(week: Week | None) -> tuple[int, int] | None:
    """Return the first start and the last end of the first weekday."""
    if not week or not week[0]:
        return None
    return week[0][0].start, week[0][-1].end


def phase_at(week: Week, weekday: int, minute: int) -> Phase | None:
    """Return the phase at this time (weekday 0 = Monday), or None at night."""
    for phase in week[weekday]:
        if phase.start <= minute < phase.end:
            return phase
    return None


def change_window(
    week: Week, *, day_start: int | None = None, night_start: int | None = None
) -> Week:
    """Return a week with another first start and/or last end on all days.

    Breaks during the day survive. Raises ValueError if a day does not fit.
    """
    result: Week = []
    for day in week:
        phases = list(day)
        if phases and day_start is not None:
            phases[0] = phases[0]._replace(start=day_start)
        if phases and night_start is not None:
            phases[-1] = phases[-1]._replace(end=night_start)
        result.append(check_day(phases))
    return result
