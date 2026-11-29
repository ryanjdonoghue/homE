"""Definitions for home changes (lighting, EV charging, water heater).

The household twin in load_model.py owns each appliance's rated power and its routines (how many hours,
typical start). A change here lets the user pick only a new *start hour* for each routine: its length and
the appliance's power stay fixed, so energy is conserved and only the timing moves. Each routine can be
restricted to a period (morning routines stay before noon, evening ones after) so the schedule stays
believable.
"""

from copy import deepcopy
from copy import deepcopy
from dataclasses import dataclass

from core.load_model import HOURS_IN_DAY, Household, Run, baseline_household, hour_window

MORNING = (0, 12)
EVENING = (12, 24)


@dataclass
class ScheduleSegment:
    """One independently-reschedulable routine of an appliance (e.g. a water heater's morning reheat)."""

    label: str
    hours: int  # fixed run length: what the task needs
    naive_start: int  # typical start time (the naive schedule)
    default_start_hour: int  # where the start-time slider begins
    # The window a rescheduled run must stay inside (no wrapping): morning routines stay before noon,
    # evening routines after it. None = anywhere (a run may wrap past midnight).
    period: tuple[int, int] | None = None

    @property
    def naive_hours(self) -> list[int]:
        return hour_window(self.naive_start, self.hours)

    def start_hours(self) -> list[int]:
        """Every start hour whose whole run fits inside the period."""
        if self.period is None:
            return list(range(HOURS_IN_DAY))
        lo, hi = self.period
        return list(range(lo, hi - self.hours + 1))


@dataclass
class ScheduleChange:
    """A reschedulable asset: one or more routines, each with a start hour the user can move."""

    name: str
    description: str
    appliance_name: str
    segments: list[ScheduleSegment]

    def appliance(self, house: Household):
        return next(a for a in house.appliances if a.name == self.appliance_name)

    def rated_kw(self, house: Household) -> float:
        return self.appliance(house).rated_kw

    def asset_curve(self, house: Household) -> list[float]:
        """Hourly kW of just this change's appliance, not the whole house."""
        return list(self.appliance(house).hourly_kw)

    def apply(self, house: Household, starts: list[int]) -> Household:
        """Return a twin with each routine moved to its chosen start hour.

        `starts` has one start hour per segment, in the same order as self.segments. Run lengths and the
        appliance's power do not change, so the appliance's daily energy is identical.
        """
        if len(starts) != len(self.segments):
            raise ValueError(f"{self.name}: expected {len(self.segments)} start hours, got {len(starts)}")
        twin = deepcopy(house)
        self.appliance(twin).runs = [Run(seg.label, start, seg.hours) for seg, start in zip(self.segments, starts)]
        return twin


def _segments(appliance_name: str, setup: dict[str, tuple[int, tuple[int, int] | None]]) -> list[ScheduleSegment]:
    """Build segments from the appliance's own routines, adding each one's slider default and period."""
    appliance = next(a for a in baseline_household().appliances if a.name == appliance_name)
    return [
        ScheduleSegment(run.label, run.hours, run.start_hour, *setup[run.label])
        for run in appliance.runs
    ]


CHANGES = [
    ScheduleChange(
        name="EV charging",
        description="Move car charging away from right-after-work to a window you choose.",
        appliance_name="ev_charger",
        segments=_segments("ev_charger", {"Evening charge": (23, None)}),
    ),
    ScheduleChange(
        name="Water heater",
        description="Use a timer to pre-heat water in windows you choose instead of reheating at peak usage times.",
        appliance_name="water_heater",
        segments=_segments("water_heater", {"Morning routine": (2, MORNING), "Evening routine": (21, EVENING)}),
    ),
    ScheduleChange(
        name="Lighting",
        description="Use smart lighting to move usage in each routine into a window you choose.",
        appliance_name="lighting",
        segments=_segments("lighting", {"Morning routine": (5, MORNING), "Evening routine": (17, EVENING)}),
    ),
]
