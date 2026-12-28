"""Test the format of the switching times."""

import pytest

from custom_components.easytron.schedule import (
    END_OF_DAY,
    Phase,
    change_window,
    check_day,
    day_window,
    format_week,
    parse_week,
    phase_at,
    week_to_dict,
)

from .conftest import week


def test_slots_are_times_with_day_temperature() -> None:
    schedule = week(("04:00", "12:00"), ("16:30", "20:30"))
    schedule[20] = {"from": "22:00", "to": "00:00", "type": "L"}
    parsed = parse_week(schedule)
    assert day_window(parsed) == (240, 1230)
    assert phase_at(parsed, 3, 239) is None
    assert phase_at(parsed, 3, 240) == Phase(240, 720)
    assert phase_at(parsed, 3, 720) is None
    assert phase_at(parsed, 6, 1439) == Phase(1320, END_OF_DAY, "L")


def test_written_like_the_app() -> None:
    schedule = week(("16:20", "24:00"), ("04:00", "09:10"))
    schedule[3:6] = [None] * 3
    written = format_week(parse_week(schedule))
    assert written["from"].startswith("04:00,16:20,,,,,04:00,")
    assert written["to"].startswith("9:10,24:00,,,,,9:10,")
    assert written["type"].startswith("H,H,,,,,H,")
    assert {len(value.split(",")) for value in written.values()} == {21}


def test_readable() -> None:
    schedule = week()
    schedule[18:20] = [
        {"from": "06:00", "to": "09:00", "type": "L"},
        {"from": "10:00", "to": "24:00", "type": "H"},
    ]
    readable = week_to_dict(parse_week(schedule))
    assert readable["saturday"] == []
    assert readable["sunday"] == [
        {"from": "06:00", "to": "09:00", "type": "L"},
        {"from": "10:00", "to": "24:00"},
    ]
    assert list(week_to_dict(None).values()) == [[]] * 7


def test_change_keeps_breaks_types_and_weekdays() -> None:
    schedule = week(("06:00", "09:00"), ("15:00", "21:00"), kind="L")
    schedule[15:18] = [None] * 3
    schedule[18:21] = [{"from": "08:00", "to": "23:00", "type": "H"}, None, None]
    changed = change_window(parse_week(schedule), day_start=330, night_start=1300)
    assert changed[0] == [Phase(330, 540, "L"), Phase(900, 1300, "L")]
    assert changed[5] == []
    assert changed[6] == [Phase(330, 1300)]


def test_always_day_may_be_stored_twice() -> None:
    schedule = week(("00:00", "24:00"), ("00:00", "24:00"), kind="L")
    assert change_window(parse_week(schedule), day_start=360) == (
        [[Phase(360, END_OF_DAY, "L")]] * 7
    )


@pytest.mark.parametrize(
    "schedule",
    [
        None,
        [],
        [None] * 21,
        [{"from": "", "to": "", "type": ""}] * 21,
        [{"from": 6, "to": 14, "type": "H"}],
        [{"to": "14:00"}],
        [{"from": "6", "to": "x"}],
        week(("06:00", "14:00")) * 2,
    ],
)
def test_unknown_schedule(schedule: list | None) -> None:
    assert parse_week(schedule) is None
    assert day_window(parse_week(schedule)) is None


def test_invalid_days() -> None:
    with pytest.raises(ValueError, match="at most 3"):
        check_day([Phase(hour * 60, hour * 60 + 30) for hour in range(4)])
    with pytest.raises(ValueError, match="end after"):
        check_day([Phase(60, 60)])
    with pytest.raises(ValueError, match="overlap"):
        check_day([Phase(60, 180), Phase(120, 240)])
    assert check_day([Phase(120, 240), Phase(60, 120)])[0] == Phase(60, 120)
    with pytest.raises(ValueError, match="end after"):
        change_window(parse_week(week(("06:00", "14:00"))), day_start=900)
