"""Speed modes, action pacing and a weekly usage meter.

Public Skydive numbers this module is calibrated against:

* "Fastest" mode clicks ~300 times per minute  -> 0.2 s minimum action interval.
* Weekly allowance at Default speed: ~5 h (Pro 100), ~10 h (Pro 200), ~25 h (Pro 500).
* Pro 500 at maximum speed lasts only ~2.7 h -> Fastest costs 25 / 2.7 ~= 9.26x Default.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from enum import Enum
from typing import Callable


@dataclass(frozen=True)
class SpeedProfile:
    label: str
    min_interval: float  # seconds between two actions
    glide: float  # cursor travel animation time
    screenshot_max_dim: int
    cost_weight: float  # usage units per wall-clock second, relative to Default

    @property
    def max_actions_per_minute(self) -> float:
        return 60.0 / self.min_interval


class SpeedMode(Enum):
    DEFAULT = SpeedProfile("Default", 0.60, 0.20, 1280, 1.0)
    FAST = SpeedProfile("Fast", 0.35, 0.08, 1024, 3.0)
    FASTEST = SpeedProfile("Fastest", 0.20, 0.0, 768, 25 / 2.7)

    @property
    def profile(self) -> SpeedProfile:
        return self.value

    @classmethod
    def parse(cls, name: str | "SpeedMode") -> "SpeedMode":
        if isinstance(name, SpeedMode):
            return name
        try:
            return cls[name.strip().upper()]
        except KeyError as exc:
            raise ValueError(f"unknown speed {name!r}; choose default/fast/fastest") from exc


class Pacer:
    """Rate-limits actions to the current speed mode. Clock and sleep are injectable."""

    def __init__(self, mode: SpeedMode = SpeedMode.DEFAULT,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.mode = mode
        self._clock = clock
        self._sleep = sleep
        self._last: float | None = None
        self.stamps: list[float] = []

    def wait(self) -> float:
        """Block until the next action may run. Returns the time slept."""
        now = self._clock()
        slept = 0.0
        if self._last is not None:
            due = self._last + self.mode.profile.min_interval
            if due > now:
                slept = due - now
                self._sleep(slept)
                now = self._clock()
        self._last = now
        self.stamps.append(now)
        return slept

    def actions_per_minute(self) -> float:
        if len(self.stamps) < 2:
            return 0.0
        span = self.stamps[-1] - self.stamps[0]
        return 60.0 * (len(self.stamps) - 1) / span if span > 0 else float("inf")


PLANS_DEFAULT_HOURS = {"pro100": 5.0, "pro200": 10.0, "pro500": 25.0}


class UsageExhausted(RuntimeError):
    pass


class UsageMeter:
    """Weekly budget expressed in 'Default-speed seconds'."""

    def __init__(self, plan: str = "pro200", used_units: float = 0.0) -> None:
        if plan not in PLANS_DEFAULT_HOURS:
            raise ValueError(f"unknown plan {plan!r}")
        self.plan = plan
        self.budget_units = PLANS_DEFAULT_HOURS[plan] * 3600.0
        self.used_units = used_units

    def charge(self, seconds: float, mode: SpeedMode) -> float:
        units = seconds * mode.profile.cost_weight
        if self.used_units + units > self.budget_units:
            self.used_units = self.budget_units
            raise UsageExhausted(f"weekly {self.plan} allowance used up")
        self.used_units += units
        return units

    def remaining_hours(self, mode: SpeedMode = SpeedMode.DEFAULT) -> float:
        return (self.budget_units - self.used_units) / mode.profile.cost_weight / 3600.0

    def weekly_hours(self, mode: SpeedMode = SpeedMode.DEFAULT) -> float:
        return self.budget_units / mode.profile.cost_weight / 3600.0
