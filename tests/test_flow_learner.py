"""Test what is learned from the rooms, without Home Assistant."""

from datetime import datetime, timedelta
import json
import math

import pytest

from custom_components.easytron.flow_learner import (
    Advice,
    FlowLearner,
    Line,
    RoomSample,
    Sample,
    Settings,
)

START = datetime(2026, 11, 2)
STEP = timedelta(minutes=10)
USUAL = Settings(0.6, 22.5)


def swing(now: datetime) -> float:
    """Return an outdoor temperature that is highest in the afternoon."""
    return 2.5 * math.sin((now.hour + now.minute / 60 - 9) / 12 * math.pi)


def curve(outdoor: float, settings: Settings) -> float:
    """Calculate the flow target like the heat pump in the tested system."""
    slope, setpoint = settings
    return round(setpoint + 0.875 * slope * (setpoint - outdoor) + 1.6, 1)


def observe(
    learner: FlowLearner,
    days: int,
    shortages: dict[str, float],
    *,
    start: datetime = START,
    outdoor: float = 5,
    trend: float = 0,
    settings: Settings = USUAL,
    **extra: object,
) -> datetime:
    """Let rooms stay below a target of 21 °C by the given values."""
    now = start
    rooms = {room: RoomSample(21 - missing, 21) for room, missing in shortages.items()}
    while now < start + timedelta(days=days):
        temperature = round(outdoor + trend * (now - start).days + swing(now), 1)
        learner.add(
            now,
            Sample(
                temperature,
                curve(temperature, settings),
                rooms,
                settings=settings,
                **extra,
            ),
        )
        now += STEP
    learner.add(now, Sample(outdoor, curve(outdoor, settings), {}, settings=settings))
    return now


def advise(learner: FlowLearner, outdoor: float = 5, **extra: object) -> Advice:
    flow = curve(outdoor, learner.settings)
    return learner.advice(outdoor, flow, **extra)


def test_current_curve() -> None:
    learner = FlowLearner()
    assert learner.current_curve is None
    observe(learner, 1, {"1": 0})
    line = learner.current_curve
    assert line.slope == pytest.approx(-0.525, abs=0.01)
    assert line.at(0) == pytest.approx(35.9, abs=0.1)


def test_flat_curve_is_not_used() -> None:
    """A heat pump at its minimum does not show its curve."""
    learner = FlowLearner()
    for step in range(200):
        now = START + step * STEP
        learner.add(now, Sample(5 + swing(now), 26, {}))
    assert learner.current_curve is None


@pytest.mark.parametrize(
    ("shortage", "verdict", "difference"),
    [(-0.1, "lower", -1), (0.4, "keep", 0), (1, "raise", 1.8), (5, "raise", 3)],
)
def test_verdict(shortage: float, verdict: str, difference: float) -> None:
    learner = FlowLearner()
    observe(learner, 2, {"1": shortage, "2": -0.2})
    assert advise(learner).verdict == "collecting"
    learner = FlowLearner()
    observe(learner, 3, {"1": shortage, "2": -0.2})
    advice = advise(learner)
    assert advice.days == 3
    assert advice.verdict == verdict
    assert advice.difference == pytest.approx(difference, abs=0.25)
    assert advice.flow == pytest.approx(33.3 + difference, abs=0.25)
    assert not advice.slope_learned
    assert next(iter(advice.shortages)) == "1"
    # Without current temperatures the curve is still known.
    advice = learner.advice(None, None)
    assert advice.recommended_curve is not None
    assert advice.flow is None


def test_excluded_rooms_and_tolerance() -> None:
    learner = FlowLearner()
    observe(learner, 4, {"1": 1, "2": 0})
    assert advise(learner).verdict == "raise"
    assert advise(learner, tolerance=2).verdict == "lower"
    assert advise(learner, excluded=["1"]).verdict == "lower"
    assert advise(learner, excluded=["1", "2"]) == Advice(
        current_curve=learner.current_curve
    )


def test_days_that_do_not_count() -> None:
    summer = FlowLearner()
    observe(summer, 4, {"1": 0}, outdoor=17)
    not_heating = FlowLearner()
    observe(not_heating, 4, {"1": 0}, heating=False)
    no_rooms = FlowLearner()
    observe(no_rooms, 4, {})
    warm_rooms = FlowLearner()
    observe(warm_rooms, 4, {"1": -2})
    for learner in (summer, not_heating, no_rooms, warm_rooms):
        assert learner.days == []
        assert learner.last_day is not None


def test_heating_circuit_off() -> None:
    learner = FlowLearner()
    for step in range(200):
        learner.add(START + step * STEP, Sample(20, 5, {"1": RoomSample(21, 21)}))
    assert learner.days == []
    assert learner.curve.weight == 0


def test_changed_setting() -> None:
    """Days before a change only count as far as they still say something."""
    learner = FlowLearner()
    now = observe(learner, 4, {"1": 0})
    lower = Settings(0.6, 21)
    now = observe(learner, 1, {"1": 0}, start=now, settings=lower)
    assert learner.last_day.settings_changed
    assert len(learner.days) == 4
    # It was warm enough with a warmer flow. That does not help any more.
    assert advise(learner).days == 0
    now = observe(learner, 3, {"1": 1}, start=now, settings=lower)
    assert advise(learner).verdict == "raise"
    # Back to the old setting: too cold with a colder flow is not news.
    now = observe(learner, 1, {"1": 0}, start=now)
    observe(learner, 1, {"1": 0}, start=now)
    assert advise(learner).days == 5
    assert advise(learner).verdict == "lower"


def test_unknown_setting_is_no_change() -> None:
    """The heat pump is unavailable for a moment after every restart."""
    learner = FlowLearner()
    now = observe(learner, 1, {"1": 0})
    weight = learner.curve.weight
    for settings in (Settings(), Settings(None, 22.5), USUAL):
        now += STEP
        learner.add(now, Sample(5, 33.3, {}, settings=settings))
        assert learner.settings == USUAL
    assert not learner.day.settings_changed
    assert learner.curve.weight > weight
    learner.add(now + STEP, Sample(5, 33.3, {}, settings=Settings(0.7, None)))
    assert learner.day.settings_changed
    assert learner.settings == Settings(0.7, 22.5)


def test_slope() -> None:
    """Too cold only in cold weather: steeper curve, lower room setpoint."""
    learner = FlowLearner()
    now = observe(learner, 7, {"1": 0}, outdoor=12, trend=-0.2)
    observe(learner, 7, {"1": 1.5}, outdoor=2, trend=-0.5, start=now)
    advice = advise(learner)
    assert advice.slope_learned
    assert advice.recommended_curve.slope < advice.current_curve.slope - 0.05
    assert advice.recommended_curve.at(-5) > advice.current_curve.at(-5) + 2
    assert advice.recommended_curve.at(12) < advice.current_curve.at(12) + 0.5
    assert advice.settings.slope > 0.65
    # The recommended settings give the recommended curve.
    for outdoor in (0, 10):
        assert curve(outdoor, advice.settings) == pytest.approx(
            advice.recommended_curve.at(outdoor), abs=0.3
        )


def test_example_of_the_manufacturer() -> None:
    """Too cold in spring but fine in winter, from the manual of the heat pump.

    It changes the slope from 1.0 to 0.83 and the setpoint from 20 to 23.2 °C.
    """
    learner = FlowLearner()
    learner.settings = Settings(1.0, 20)
    current = Line(-0.875, 0, 37.5)
    wanted = Line(-0.875 * 0.83, -15, current.at(-15))
    slope, setpoint = learner._recommended_settings(current, wanted)
    assert slope == 0.83
    assert setpoint == pytest.approx(23.2, abs=0.3)


def test_settings_that_are_not_known() -> None:
    learner = FlowLearner()
    current, wanted = Line(-0.5, 0, 35), Line(-0.6, 5, 34.5)
    assert learner._recommended_settings(current, wanted) == Settings()
    learner.settings = Settings(None, 20)
    # Two degrees more at 5 °C, one degree setpoint changes the flow by 1.5.
    assert learner._recommended_settings(current, wanted) == Settings(None, 21.3)


def test_room_has_to_settle() -> None:
    learner = FlowLearner()
    warm = Sample(5, 33, {"1": RoomSample(20, 21)})
    cold = Sample(5, 33, {"1": RoomSample(20, 18)})
    steps = [cold] * 6 + [warm] * 30 + [Sample(5, 33, {})] + [warm] * 23
    for step, sample in enumerate(steps):
        learner.add(START + step * STEP, sample)
    # Of 30 steps the first 24 are needed to settle. A room that was away in
    # between, for example with an open window, has to settle again.
    assert learner.day.rooms["1"].weight == 60
    assert learner.day.rooms["1"].value == 1


def test_warm_up() -> None:
    learner = FlowLearner()
    now = START
    for _ in range(3):
        for minutes, temperature, target in (
            (0, 19, 18),
            (10, 19, 21),
            (60, 20, 21),
            (100, 20.8, 21),
            (110, 21, 21),
        ):
            sample = Sample(5, 33, {"1": RoomSample(temperature, target)})
            learner.add(now + timedelta(minutes=minutes), sample)
        assert learner.warm_up_time("2", 2) is None
        now += timedelta(days=1)
    assert learner.warm_ups == {"1": [(1.8, 90)] * 3}
    assert learner.minutes_per_degree("1") == 50
    assert learner.warm_up_time("1", 3) == timedelta(minutes=150)
    # In the evening the room is still warm, but it will cool down.
    assert learner.warm_up_time("1", 0) == timedelta(minutes=90)


def test_small_warm_up_is_not_precise_enough() -> None:
    learner = FlowLearner()
    for step, (temperature, target) in enumerate([(20.5, 18), (20.5, 21), (21, 21)]):
        sample = Sample(5, 33, {"1": RoomSample(temperature, target)})
        learner.add(START + step * STEP, sample)
    assert learner.warm_ups == {}


def test_warm_up_that_takes_too_long() -> None:
    learner = FlowLearner()
    for step in range(100):
        temperature = 19 if step < 60 else 21
        sample = Sample(5, 33, {"1": RoomSample(temperature, 21 if step else 18)})
        learner.add(START + step * STEP, sample)
    assert learner.warm_ups == {}


def test_heat_pump() -> None:
    learner = FlowLearner()
    for step in range(145):
        heating = step % 24 < 6
        flow = 35 if heating else 25
        learner.add(START + step * STEP, Sample(5, 33, {}, flow, heating))
    day = learner.last_day
    assert day.starts == 5  # it was already heating at midnight
    assert day.heating_minutes == 350
    assert day.deviation.value == 2


def test_storage() -> None:
    learner = FlowLearner()
    now = observe(learner, 4, {"1": 1, "2": 0}, flow=34, heating=True)
    learner.warm_ups["1"] = [(1.5, 60)]
    learner.add(now, Sample(5, 33.3, {"1": RoomSample(20, 21)}, settings=USUAL))
    stored = json.loads(json.dumps(learner.as_dict()))
    copy = FlowLearner.from_dict(stored)
    assert copy.as_dict() == learner.as_dict()
    assert advise(copy) == advise(learner)
    assert advise(copy).verdict == "raise"
    empty = FlowLearner().as_dict()
    assert FlowLearner.from_dict(json.loads(json.dumps(empty))).as_dict() == empty


# Loss and radiator power per hour, day and night target, day phase
HOUSE = {
    "living": (0.030, 0.075, 21, 18, (6, 22)),
    "child": (0.035, 0.070, 21, 19, (6, 20)),
    "office": (0.030, 0.080, 21, 21, (0, 24)),
}


@pytest.mark.parametrize("settings", [Settings(0.8, 23.5), Settings(0.4, 19.5)])
def test_finds_the_lowest_flow_temperature(settings: Settings) -> None:
    """Follow the advice in a simulated house until nothing changes any more."""
    learner = FlowLearner()
    temperatures = dict.fromkeys(HOUSE, 20.5)
    now, changes = START, []
    while now < START + timedelta(days=70):
        day = (now - START).days
        outdoor = 5 + 4 * math.sin(day / 11 * 2 * math.pi) + swing(now)
        flow = curve(outdoor, settings)
        rooms = {}
        for name, (loss, power, warm, cool, (start, end)) in HOUSE.items():
            target = warm if start <= now.hour < end else cool
            room = temperatures[name]
            valve = min(max((target + 0.15 - room) / 0.5, 0), 1)
            change = valve * power * max(flow - room, 0) - loss * (room - outdoor)
            temperatures[name] = room + change * STEP.total_seconds() / 3600
            rooms[name] = RoomSample(round(temperatures[name], 2), target)
        learner.add(now, Sample(round(outdoor, 1), flow, rooms, settings=settings))
        now += STEP
        if now.hour == 1 and now.minute == 0 and day % 4 == 0:
            recommended = learner.advice(outdoor, flow).settings
            if recommended.slope is not None:
                changes.append((day, abs(recommended.room_setpoint - settings[1])))
                settings = recommended

    for outdoor in (0, 5, 10):
        needed = max(
            warm + loss / power * (warm - outdoor)
            for loss, power, warm, _, _ in HOUSE.values()
        )
        # A bit more than in a steady state, as rooms warm up in the morning.
        assert needed - 0.5 < curve(outdoor, settings) < needed + 3
    assert all(change <= 0.5 for day, change in changes if day > 50)
