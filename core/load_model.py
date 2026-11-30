"""A small digital twin of a home: three appliances, each with a rated power and daily routines.

Every appliance is described by what it needs, not by a made-up hourly curve:
  * rated_kw   the average power it draws while it is running (a device property, constant)
  * routines   how many hours each routine runs per day, and when it typically starts

The hourly load curve is derived: rated_kw in the hours a routine is running, zero otherwise. So energy
is always rated_kw x hours, and moving a routine to a different start hour moves energy without creating
or destroying any. home_changes.py rescheduling therefore changes *when* an appliance runs, never how much.

The numbers below are documented assumptions (see docs/METHODS.md, "Household model"). The typical start
times are illustrations, not measured behaviour.
"""

from dataclasses import dataclass, field

HOURS_IN_DAY = 24


def hour_window(start_hour: int, hours: int) -> list[int]:
    """The `hours` consecutive hours starting at `start_hour`, wrapping past midnight."""
    return [(start_hour + offset) % HOURS_IN_DAY for offset in range(hours)]


@dataclass(frozen=True)
class Run:
    """One routine: the appliance runs for `hours` consecutive hours starting at `start_hour`."""

    label: str
    start_hour: int
    hours: int

    def __post_init__(self):
        if not 0 <= self.start_hour < HOURS_IN_DAY:
            raise ValueError(f"{self.label}: start_hour must be 0-{HOURS_IN_DAY - 1}, got {self.start_hour}")
        if not 1 <= self.hours <= HOURS_IN_DAY:
            raise ValueError(f"{self.label}: hours must be 1-{HOURS_IN_DAY}, got {self.hours}")


@dataclass
class Appliance:
    """A household end-use: constant power while running, plus the routines that say when it runs."""

    name: str
    rated_kw: float  # average power while running
    runs: list[Run]

    def __post_init__(self):
        if self.rated_kw <= 0:
            raise ValueError(f"{self.name}: rated_kw must be positive, got {self.rated_kw}")
        if not self.runs:
            raise ValueError(f"{self.name}: needs at least one run")

    @property
    def hourly_kw(self) -> list[float]:
        """24 values: rated_kw in each hour any routine is running. One device cannot draw more than its
        rating, so overlapping routines do not stack (schedules keep routines in separate periods)."""
        on = {hour for run in self.runs for hour in hour_window(run.start_hour, run.hours)}
        return [self.rated_kw if hour in on else 0.0 for hour in range(HOURS_IN_DAY)]

    @property
    def daily_kwh(self) -> float:
        return sum(self.hourly_kw)


@dataclass
class Household:
    """A digital twin of a house: the set of appliances driving its load."""

    appliances: list[Appliance] = field(default_factory=list)

    def add(self, appliance: Appliance) -> None:
        self.appliances.append(appliance)

    def hourly_load_kw(self) -> list[float]:
        """Sum every appliance's draw into one 24-hour household load curve."""
        totals = [0.0] * HOURS_IN_DAY
        for appliance in self.appliances:
            for hour, kw in enumerate(appliance.hourly_kw):
                totals[hour] += kw
        return totals


def baseline_household() -> Household:
    """A home with three efficient assets, each on its naive (unoptimized) schedule: running whenever the
    occupant happens to use it, with no regard for grid conditions or time-of-use pricing. home_changes.py
    changes when these run, not what they are.

    Assumptions (docs/METHODS.md, "Household model"):
      EV charger   Level 1, 1.4 kW (12 A at 120 V), 6 h each evening  -> 8.4 kWh, about 30 miles (3.60 mi/kWh)
      Water heater electric tank, 2.4 kW average while heating, 1 h morning + 2 h evening -> 7.2 kWh (2,628 kWh/yr)
      Lighting     LED, 0.3 kW in use, 2 h morning + 4 h evening       -> 1.8 kWh
    """
    house = Household()
    house.add(Appliance("lighting", 0.3, [Run("Morning routine", 6, 2), Run("Evening routine", 18, 4)]))
    house.add(Appliance("water_heater", 2.4, [Run("Morning routine", 6, 1), Run("Evening routine", 18, 2)]))
    house.add(Appliance("ev_charger", 1.4, [Run("Evening charge", 18, 6)]))
    return house
