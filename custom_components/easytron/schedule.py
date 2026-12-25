"""Pure helpers for heatapp switching times (no Home Assistant imports).

The base station returns 21 entries: 7 weekdays with 3 slots each. A used slot
is ``{"from": 6, "to": 22, "type": "H"}``, an unused one is ``None``. Writing
uses the same order as a pipe-separated string of ``from-to`` pairs.

The ``type`` decides what a slot means:

* ``H`` - heating: the slot is a *day* period, everything else is night.
* ``L`` (or no type) - the slot is a *night* period, everything else is day.
  A slot spanning 0-24 is how the app stores "always day" in this variant.
"""

from __future__ import annotations

from typing import Any

DAYS = 7
SLOTS_PER_DAY = 3
SLOT_COUNT = DAYS * SLOTS_PER_DAY

Slot = tuple[float, float] | None


def parse_slots(switchingtimes: list[Any] | None) -> list[Slot]:
    """Return exactly 21 slots as (from, to) or None."""
    slots: list[Slot] = []
    for entry in (switchingtimes or [])[:SLOT_COUNT]:
        if not entry or entry.get("from") is None or entry.get("to") is None:
            slots.append(None)
        else:
            slots.append((float(entry["from"]), float(entry["to"])))
    return slots + [None] * (SLOT_COUNT - len(slots))


def is_day_schedule(switchingtimes: list[Any] | None) -> bool:
    """True if the slots describe day periods (type H)."""
    return any(e and e.get("type") == "H" for e in switchingtimes or [])


def day_window(switchingtimes: list[Any] | None) -> tuple[float, float] | None:
    """Return (day start, night start) in hours for the first weekday.

    (0, 24) means "always day". None means the schedule is unknown or empty.
    """
    used = [s for s in parse_slots(switchingtimes)[:SLOTS_PER_DAY] if s]
    if not used:
        return None
    if is_day_schedule(switchingtimes):
        return min(s[0] for s in used), max(s[1] for s in used)
    if all(s == (0, 24) for s in used):
        return 0.0, 24.0
    day_start, night_start = 0.0, 24.0
    for start, end in used:
        if start < 1:
            day_start = end
        if end >= 23.5:
            night_start = start
    return day_start, night_start


def is_day_at(
    switchingtimes: list[Any] | None, weekday: int, hours: float
) -> bool | None:
    """Tell whether the day temperature applies (weekday 0 = Monday).

    None means the schedule is unknown or empty.
    """
    slots = parse_slots(switchingtimes)
    if not any(slots):
        return None
    today = slots[weekday * SLOTS_PER_DAY : (weekday + 1) * SLOTS_PER_DAY]
    inside = any(s and s[0] <= hours < s[1] for s in today)
    if is_day_schedule(switchingtimes):
        return inside
    return not inside or (0, 24) in today


def change_window(
    switchingtimes: list[Any] | None,
    *,
    day_start: float | None = None,
    night_start: float | None = None,
) -> list[Slot]:
    """Return new slots with another day start and/or night start on all days.

    Raises ValueError if the result would not be a valid schedule.
    """
    slots = parse_slots(switchingtimes)
    if not any(slots):
        raise ValueError("the current schedule is empty or unknown")

    if not is_day_schedule(switchingtimes):
        current = day_window(switchingtimes) or (0.0, 24.0)
        start = current[0] if day_start is None else day_start
        end = current[1] if night_start is None else night_start
        if start >= end:
            raise ValueError("day must start before night")
        return _night_slots(start, end) * DAYS

    result: list[Slot] = []
    for day in range(DAYS):
        used = sorted(
            s for s in slots[day * SLOTS_PER_DAY : (day + 1) * SLOTS_PER_DAY] if s
        )
        if used:
            # Only move the outer edges, so breaks during the day survive.
            if day_start is not None:
                used[0] = (day_start, used[0][1])
            if night_start is not None:
                used[-1] = (used[-1][0], night_start)
            if any(start >= end for start, end in used):
                raise ValueError("day must start before night")
        result.extend(used + [None] * (SLOTS_PER_DAY - len(used)))
    return result


def _night_slots(day_start: float, night_start: float) -> list[Slot]:
    if day_start <= 0 and night_start >= 24:
        return [(0.0, 24.0), (0.0, 24.0), None]
    slots: list[Slot] = []
    if day_start > 0:
        slots.append((0.0, day_start))
    if night_start < 24:
        slots.append((night_start, 24.0))
    return slots + [None] * (SLOTS_PER_DAY - len(slots))


def format_slots(slots: list[Slot]) -> str:
    """Serialise slots for /api/room/switchingtimes/set."""
    return "|".join(f"{s[0]:g}-{s[1]:g}" if s else "" for s in slots)
