"""Test the format of the switching times."""

import pytest

from custom_components.easytron.schedule import (
    change_window,
    day_window,
    format_slots,
    is_day_at,
)

from .conftest import week


def test_heating_slots_are_day_periods() -> None:
    schedule = week((6, 14))
    assert day_window(schedule) == (6, 14)
    assert is_day_at(schedule, 3, 10) is True
    assert is_day_at(schedule, 3, 20) is False
    assert is_day_at(week((0, 24)), 0, 3) is True


def test_night_slots() -> None:
    schedule = week((0, 6), (22, 24), kind="L")
    always_day = week((0, 24), (0, 24), kind="L")
    assert day_window(schedule) == (6, 22)
    assert is_day_at(schedule, 0, 12) is True
    assert is_day_at(schedule, 0, 23) is False
    assert day_window(always_day) == (0, 24)
    assert is_day_at(always_day, 0, 3) is True
    changed = change_window(schedule, day_start=7)
    assert format_slots(changed) == "|".join(["0-7|22-24|"] * 7)
    changed = change_window(schedule, day_start=0, night_start=24)
    assert format_slots(changed) == "|".join(["0-24|0-24|"] * 7)


def test_change_keeps_breaks_and_weekdays() -> None:
    schedule = week((6, 9), (15, 21))
    schedule[18:21] = [{"from": 8, "to": 23, "type": "H"}, None, None]
    out = format_slots(change_window(schedule, day_start=5.5)).split("|")
    assert len(out) == 21
    assert out[:3] == ["5.5-9", "15-21", ""]
    assert out[18:] == ["5.5-23", "", ""]


@pytest.mark.parametrize("schedule", [None, [], [None] * 21])
def test_unknown_schedule(schedule: list | None) -> None:
    assert day_window(schedule) is None
    assert is_day_at(schedule, 0, 12) is None
    with pytest.raises(ValueError):
        change_window(schedule, day_start=6)


@pytest.mark.parametrize("schedule", [week((6, 14)), week((0, 6), (14, 24), kind="L")])
def test_invalid_window(schedule: list) -> None:
    with pytest.raises(ValueError):
        change_window(schedule, day_start=15)
