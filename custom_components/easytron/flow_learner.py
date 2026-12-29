"""Learn from the rooms how warm the flow has to be (no Home Assistant imports).

Nothing is controlled here. The base station does not report valve positions, so
the rooms themselves have to tell whether the flow was warm enough:

- A room is judged once its target has not changed for some hours. If it stays
  below the target, its valve is open and the flow was too cold.
- If all rooms reach their targets, the flow could have been a bit colder. How
  much is not known, so the advice goes down in small steps.

The curve the heat pump uses now is learned from its flow target. Every finished
day then tells at one outdoor temperature by how much this curve should be moved.
A straight line through these corrections gives the recommended curve. Days that
say nothing about the current curve do not count: rooms that were warm enough
with a warmer flow, or too cold with a much colder one.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime, timedelta
from math import sqrt
from statistics import median
from typing import Any, NamedTuple

# A longer gap between two samples only counts as this many minutes.
MAX_SAMPLE_MINUTES = 10
# Below this the heating circuit is off and has no real target.
MIN_FLOW_TARGET = 15
# Days that are warmer do not tell anything about heating.
HEATING_LIMIT = 15
INDOOR = 20

# A room has settled if its target has not changed for this long.
SETTLE_TIME = timedelta(hours=4)
# Rooms this far above their target do not need any heat at the moment.
IDLE_ABOVE_TARGET = 0.5

MIN_DAY_MINUTES = 12 * 60
MIN_ROOM_MINUTES = 60
MAX_DAYS = 60

# Flow temperature steps in degrees
STEP_DOWN = 1.0
MAX_STEP_UP = 3.0
MAX_DIFFERENCE = 5.0
KEEP_BAND = 0.5

DAYS_FOR_ADVICE = 3
DAYS_FOR_SLOPE = 7
SPREAD_FOR_SLOPE = 2.0
# Keeps the slope as it is until there is clear evidence (days * degrees²).
SLOPE_INERTIA = 60
HALF_LIFE_DAYS = 14
# Cold rooms are worse than a flow that is slightly too warm.
WEIGHT_TOO_COLD = 2

CURVE_HALF_LIFE_MINUTES = 5 * 24 * 60
CURVE_MIN_MINUTES = 6 * 60
CURVE_MIN_SPREAD = 0.7
CURVE_MIN_SLOPE = -0.05

WARM_UP_RISE = 0.5
WARM_UP_REACHED = 0.2
WARM_UP_MIN_GAP = 0.7
WARM_UP_LIMIT = timedelta(hours=8)
WARM_UPS_KEPT = 10
WARM_UPS_NEEDED = 3

COLLECTING = "collecting"
LOWER = "lower"
KEEP = "keep"
RAISE = "raise"
VERDICTS = [COLLECTING, LOWER, KEEP, RAISE]


class RoomSample(NamedTuple):
    """Temperatures of a room."""

    temperature: float
    target: float


class Settings(NamedTuple):
    """What is set at the heat pump, if known."""

    slope: float | None = None
    room_setpoint: float | None = None


class Sample(NamedTuple):
    """Everything measured at one time. Contains only rooms that can be judged."""

    outdoor: float
    flow_target: float
    rooms: dict[str, RoomSample]
    flow: float | None = None
    heating: bool | None = None
    settings: Settings = Settings()


class Line(NamedTuple):
    """A heating curve: flow temperature by outdoor temperature."""

    slope: float
    outdoor: float
    flow: float

    def at(self, outdoor: float) -> float:
        """Return the flow temperature for an outdoor temperature."""
        return self.flow + self.slope * (outdoor - self.outdoor)


@dataclass
class Mean:
    """A weighted mean value."""

    total: float = 0
    weight: float = 0

    def add(self, value: float, weight: float) -> None:
        self.total += value * weight
        self.weight += weight

    @property
    def value(self) -> float | None:
        return self.total / self.weight if self.weight else None


@dataclass
class Regression:
    """A weighted straight line through points."""

    weight: float = 0
    x: float = 0
    y: float = 0
    xx: float = 0
    xy: float = 0

    def add(self, x: float, y: float, weight: float) -> None:
        self.weight += weight
        self.x += weight * x
        self.y += weight * y
        self.xx += weight * x * x
        self.xy += weight * x * y

    def fade(self, factor: float) -> None:
        """Make everything so far less important."""
        for name in ("weight", "x", "y", "xx", "xy"):
            setattr(self, name, getattr(self, name) * factor)

    @property
    def _variance(self) -> float:
        return max(0.0, self.xx / self.weight - (self.x / self.weight) ** 2)

    @property
    def spread(self) -> float:
        """Return the standard deviation of x."""
        return sqrt(self._variance) if self.weight else 0

    def slope(self, inertia: float = 0) -> float:
        """Return the slope. Inertia pulls it towards zero if there are few points."""
        mean_x, mean_y = self.x / self.weight, self.y / self.weight
        covariance = self.xy / self.weight - mean_x * mean_y
        return covariance / (self._variance + inertia / self.weight)

    def line(self, slope: float) -> Line:
        """Return a line with this slope through the center of the points."""
        return Line(slope, self.x / self.weight, self.y / self.weight)


@dataclass
class Day:
    """What was seen on one day."""

    date: str
    outdoor: Mean = field(default_factory=Mean)
    flow_target: Mean = field(default_factory=Mean)
    # Actual flow minus target while the heat pump was heating
    deviation: Mean = field(default_factory=Mean)
    heating_minutes: float | None = None
    starts: int = 0
    settings_changed: bool = False
    # By how much settled rooms were below their target
    rooms: dict[str, Mean] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Day:
        means = {k: Mean(**raw[k]) for k in ("outdoor", "flow_target", "deviation")}
        rooms = {room: Mean(**mean) for room, mean in raw["rooms"].items()}
        return cls(**{**raw, **means, "rooms": rooms})

    @property
    def is_useful(self) -> bool:
        """Whether the day tells something about the needed flow temperature."""
        return (
            self.outdoor.weight >= MIN_DAY_MINUTES
            and (self.outdoor.value or 0) < HEATING_LIMIT
            and self.heating_minutes != 0
            and not self.settings_changed
            and bool(self.rooms)
        )

    def shortages(self, excluded: Collection[str]) -> dict[str, float]:
        """Return how far rooms were below their target on average."""
        return {
            room: mean.total / mean.weight
            for room, mean in self.rooms.items()
            if mean.weight >= MIN_ROOM_MINUTES and room not in excluded
        }

    def needed_step(self, shortage: float, tolerance: float) -> float:
        """Return by how much the flow should have been warmer or colder."""
        if shortage <= tolerance / 2:
            return -STEP_DOWN
        if shortage <= tolerance:
            return 0
        # With an open valve the room settles where the heat it gets, which grows
        # with (flow - room), equals its loss, which grows with (room - outdoor).
        # One degree more in the room takes 1 + ratio degrees more in the flow.
        ratio = ((self.flow_target.value or 0) - INDOOR) / (
            INDOOR - (self.outdoor.value or 0)
        )
        return min(shortage * (1 + min(max(ratio, 0.2), 2)), MAX_STEP_UP)


@dataclass
class RoomProgress:
    """How long a room has had its target, and whether it is warming up."""

    target: float
    since: datetime
    start_temperature: float | None = None


@dataclass(frozen=True)
class Advice:
    """What was learned so far."""

    days: int = 0
    verdict: str = COLLECTING
    flow: float | None = None
    difference: float | None = None
    recommended_curve: Line | None = None
    current_curve: Line | None = None
    # Whether the slope is a result, or just taken over from the current curve
    slope_learned: bool = False
    outdoor_range: tuple[float, float] | None = None
    settings: Settings = field(default_factory=Settings)
    # By how much each room was below its target, the worst one first
    shortages: dict[str, float] = field(default_factory=dict)


@dataclass
class _Evidence:
    """What the finished days say about the current curve."""

    # By how much the flow should change, by outdoor temperature
    corrections: Regression = field(default_factory=Regression)
    outdoor: list[float] = field(default_factory=list)
    rooms: dict[str, Mean] = field(default_factory=dict)


class FlowLearner:
    """Collects samples and derives a heating curve from them."""

    def __init__(self) -> None:
        self.day: Day | None = None
        self.last_day: Day | None = None
        self.days: list[Day] = []
        self.curve = Regression()
        self.settings = Settings()
        self.rooms: dict[str, RoomProgress] = {}
        # (degrees, minutes) of the last times a room was warmed up
        self.warm_ups: dict[str, list[tuple[float, float]]] = {}
        self._last_time: datetime | None = None
        self._was_heating: bool | None = None

    # -- storage -----------------------------------------------------------
    def as_dict(self) -> dict[str, Any]:
        """Return everything as JSON data."""
        return {
            "day": asdict(self.day) if self.day else None,
            "last_day": asdict(self.last_day) if self.last_day else None,
            "days": [asdict(day) for day in self.days],
            "curve": asdict(self.curve),
            "settings": list(self.settings),
            "rooms": {
                room: {**asdict(progress), "since": progress.since.isoformat()}
                for room, progress in self.rooms.items()
            },
            "warm_ups": self.warm_ups,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> FlowLearner:
        """Continue with stored data."""
        learner = cls()
        learner.day = Day.from_dict(raw["day"]) if raw["day"] else None
        learner.last_day = Day.from_dict(raw["last_day"]) if raw["last_day"] else None
        learner.days = [Day.from_dict(day) for day in raw["days"]]
        learner.curve = Regression(**raw["curve"])
        learner.settings = Settings(*raw["settings"])
        learner.rooms = {
            room: RoomProgress(
                **{**progress, "since": datetime.fromisoformat(progress["since"])}
            )
            for room, progress in raw["rooms"].items()
        }
        learner.warm_ups = {
            room: [(degrees, minutes) for degrees, minutes in warm_ups]
            for room, warm_ups in raw["warm_ups"].items()
        }
        return learner

    # -- collecting ----------------------------------------------------------
    def add(self, now: datetime, sample: Sample) -> None:
        """Add a sample. ``now`` is the local time."""
        minutes = 0.0
        if self._last_time is not None:
            passed = (now - self._last_time).total_seconds() / 60
            minutes = min(max(passed, 0), MAX_SAMPLE_MINUTES)
        self._last_time = now

        today = now.date().isoformat()
        if self.day is None or self.day.date != today:
            self._finish_day()
            self.day = Day(today)
        if sample.flow_target < MIN_FLOW_TARGET:
            return

        if self._use_settings(sample.settings):
            self.day.settings_changed = True
            self.curve = Regression()
        self.curve.fade(0.5 ** (minutes / CURVE_HALF_LIFE_MINUTES))
        self.curve.add(sample.outdoor, sample.flow_target, minutes)

        self.day.outdoor.add(sample.outdoor, minutes)
        self.day.flow_target.add(sample.flow_target, minutes)
        self._add_heating(self.day, sample, minutes)
        self._add_rooms(self.day, sample, now, minutes)

    def _use_settings(self, settings: Settings) -> bool:
        """Return whether a setting changed. Unknown ones stay as they were."""
        pairs = list(zip(self.settings, settings, strict=True))
        self.settings = Settings(*(old if new is None else new for old, new in pairs))
        return any(None not in pair and pair[0] != pair[1] for pair in pairs)

    def _add_heating(self, day: Day, sample: Sample, minutes: float) -> None:
        if sample.heating is not None:
            day.heating_minutes = day.heating_minutes or 0
            if sample.heating:
                day.heating_minutes += minutes
                day.starts += self._was_heating is False
                if sample.flow is not None:
                    day.deviation.add(sample.flow - sample.flow_target, minutes)
            self._was_heating = sample.heating

    def _add_rooms(
        self, day: Day, sample: Sample, now: datetime, minutes: float
    ) -> None:
        # Rooms that cannot be judged right now have to settle again afterwards.
        self.rooms = {k: v for k, v in self.rooms.items() if k in sample.rooms}
        for room, (temperature, target) in sample.rooms.items():
            progress = self.rooms.get(room)
            if progress is None or progress.target != target:
                warms_up = (
                    progress is not None
                    and target - progress.target >= WARM_UP_RISE
                    and target - temperature > WARM_UP_MIN_GAP
                )
                self.rooms[room] = RoomProgress(
                    target, now, temperature if warms_up else None
                )
                continue
            self._follow_warm_up(room, progress, temperature, now)
            shortage = target - temperature
            if now - progress.since >= SETTLE_TIME and shortage >= -IDLE_ABOVE_TARGET:
                day.rooms.setdefault(room, Mean()).add(shortage, minutes)

    def _follow_warm_up(
        self, room: str, progress: RoomProgress, temperature: float, now: datetime
    ) -> None:
        if progress.start_temperature is None:
            return
        if temperature >= progress.target - WARM_UP_REACHED:
            degrees = round(temperature - progress.start_temperature, 2)
            minutes = round((now - progress.since).total_seconds() / 60)
            warm_ups = self.warm_ups.setdefault(room, [])
            warm_ups.append((degrees, minutes))
            del warm_ups[:-WARM_UPS_KEPT]
            progress.start_temperature = None
        elif now - progress.since > WARM_UP_LIMIT:
            progress.start_temperature = None

    def _finish_day(self) -> None:
        if self.day is None:
            return
        self.last_day = self.day
        if self.day.is_useful:
            self.days = [*self.days, self.day][-MAX_DAYS:]

    # -- results -------------------------------------------------------------
    @property
    def current_curve(self) -> Line | None:
        """Return the curve the heat pump uses, or None if not known yet."""
        curve = self.curve
        if curve.weight < CURVE_MIN_MINUTES or curve.spread < CURVE_MIN_SPREAD:
            return None
        slope = curve.slope()
        return curve.line(slope) if slope <= CURVE_MIN_SLOPE else None

    def advice(
        self,
        outdoor: float | None,
        flow_target: float | None,
        excluded: Collection[str] = (),
        tolerance: float = 0.5,
    ) -> Advice:
        """Return what the finished days say about the needed flow temperature."""
        if (current := self.current_curve) is None:
            return Advice()
        evidence = self._evidence(current, excluded, tolerance)
        days = len(evidence.outdoor)
        worst_first = sorted(
            ((room, mean.value or 0) for room, mean in evidence.rooms.items()),
            key=lambda item: -item[1],
        )
        advice = Advice(
            days=days,
            current_curve=current,
            outdoor_range=(min(evidence.outdoor), max(evidence.outdoor))
            if days
            else None,
            shortages=dict(worst_first),
        )
        if days < DAYS_FOR_ADVICE:
            return advice

        corrections = evidence.corrections
        slope_learned = (
            days >= DAYS_FOR_SLOPE and corrections.spread >= SPREAD_FOR_SLOPE
        )
        slope = current.slope
        if slope_learned:
            slope += corrections.slope(SLOPE_INERTIA)
            slope = min(max(slope, 1.5 * current.slope), 0.5 * current.slope)
        center = corrections.line(0)
        curve = Line(slope, center.outdoor, current.at(center.outdoor) + center.flow)
        advice = replace(
            advice,
            recommended_curve=curve,
            slope_learned=slope_learned,
            settings=self._recommended_settings(current, curve),
        )
        if outdoor is None or flow_target is None:
            return advice
        difference = curve.at(outdoor) - current.at(outdoor)
        difference = min(max(difference, -MAX_DIFFERENCE), MAX_DIFFERENCE)
        verdict = KEEP
        if abs(difference) >= KEEP_BAND:
            verdict = RAISE if difference > 0 else LOWER
        return replace(
            advice,
            verdict=verdict,
            flow=flow_target + difference,
            difference=difference,
        )

    def _evidence(
        self, current: Line, excluded: Collection[str], tolerance: float
    ) -> _Evidence:
        evidence = _Evidence()
        for day in self.days:
            if not (shortages := day.shortages(excluded)):
                continue
            outdoor, flow = day.outdoor.value or 0, day.flow_target.value or 0
            step = day.needed_step(max(shortages.values()), tolerance)
            # Compared with what the current curve gives at this temperature
            warmer = flow - current.at(outdoor)
            correction = warmer + step
            if (step < 0 and warmer > KEEP_BAND) or (
                step > 0 and correction < -KEEP_BAND
            ):
                continue
            weight = 0.5 ** (self._age(day) / HALF_LIFE_DAYS)
            for room, shortage in shortages.items():
                evidence.rooms.setdefault(room, Mean()).add(shortage, weight)
            evidence.outdoor.append(outdoor)
            evidence.corrections.add(
                outdoor, correction, weight * (WEIGHT_TOO_COLD if step > 0 else 1)
            )
        return evidence

    def _age(self, day: Day) -> int:
        """Return the age in days, compared with the last useful day."""
        newest = date.fromisoformat(self.days[-1].date)
        return (newest - date.fromisoformat(day.date)).days

    def _recommended_settings(self, current: Line, wanted: Line) -> Settings:
        """Translate the recommended curve into the settings of the heat pump.

        The curve of a heat pump is proportional to its slope setting. A higher
        room setpoint moves it to the right as well as up, so one degree there
        changes the flow by 1 + steepness (measured: 1.55 at a steepness of 0.53).
        """
        slope, setpoint = self.settings
        new_slope = None
        if slope is not None:
            new_slope = round(slope * wanted.slope / current.slope, 2)
        if setpoint is None:
            return Settings(new_slope, None)
        # Without a slope setting only the level can be changed.
        steepness = -(current.slope if slope is None else wanted.slope)
        base = current.at(0) - setpoint * (1 - current.slope)
        level = wanted.flow + steepness * wanted.outdoor
        return Settings(new_slope, round((level - base) / (1 + steepness), 1))

    def warm_up_time(self, room: str, degrees: float) -> timedelta | None:
        """Return how long a room needs to get warmer, or None if not known yet.

        At least the usual difference is expected, as the room still cools down.
        """
        warm_ups = self.warm_ups.get(room, [])
        if len(warm_ups) < WARM_UPS_NEEDED:
            return None
        degrees = max(degrees, median(warm_up[0] for warm_up in warm_ups))
        return timedelta(minutes=round(degrees * self.minutes_per_degree(room)))

    def minutes_per_degree(self, room: str) -> float:
        """Return how long a room usually needs for one degree."""
        return median(
            minutes / max(degrees, 0.1) for degrees, minutes in self.warm_ups[room]
        )
