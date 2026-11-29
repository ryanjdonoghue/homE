"""Find the best start hours for a home change.

Searches every start hour for each segment against the data the app already
has: the hourly price and carbon curves of the day's HourlyContext (core/hourly_context.py). Each routine keeps its fixed run length (and the appliance its rated
power), so the appliance still gets the energy it needs; only the start hour moves.
This is an exhaustive search over the app's own numbers, not a forecast.
"""

from dataclasses import dataclass

from core.home_changes import ScheduleChange
from core.impact import environmental_impact, financial_impact
from core.load_model import Household

# weight=1 optimizes cost only, weight=0 CO2 only.
GOALS = {
    "Cheapest": 1.0,
    "Balanced": 0.5,
    "Cleanest": 0.0,
}


@dataclass
class Option:
    goal: str
    starts: list[int]  # one start hour per routine
    money: dict
    co2: dict


def _scaled(value: float, values: list[float]) -> float:
    """Position of value between the smallest (0) and largest (1) of values."""
    low, high = min(values), max(values)
    return (value - low) / (high - low) if high - low > 1e-12 else 0.0


def _evaluate(
    house: Household,
    change: ScheduleChange,
    starts: list[int],
    carbon_curve: list[float],
    rates: list[float],
):
    baseline_curve = house.hourly_load_kw()
    modified_curve = change.apply(house, starts).hourly_load_kw()
    return (
        financial_impact(baseline_curve, modified_curve, rates),
        environmental_impact(baseline_curve, modified_curve, carbon_curve),
    )


def optimize_change(
    house: Household,
    change: ScheduleChange,
    carbon_curve: list[float],
    weight: float,
    rates: list[float],
) -> list[int]:
    """Best start hour per routine for the given cost/CO2 weight.

    Routines draw from separate hours and costs add up, so each is optimized
    independently while the others stay at their defaults.
    """
    starts = [segment.default_start_hour for segment in change.segments]
    for index, segment in enumerate(change.segments):
        candidates = []
        for start in segment.start_hours():
            trial = list(starts)
            trial[index] = start
            money, co2 = _evaluate(house, change, trial, carbon_curve, rates)
            candidates.append((start, money["modified_cost_usd"], co2["modified_co2_lb"]))
        # Scale each goal across this routine's own candidates (0 = best, 1 = worst), so the
        # weight blends them evenly instead of the larger-swinging goal always winning.
        costs, co2s = [c[1] for c in candidates], [c[2] for c in candidates]
        best_start, best_score = segment.default_start_hour, None
        for start, cost, lb in candidates:
            score = weight * _scaled(cost, costs) + (1 - weight) * _scaled(lb, co2s)
            if best_score is None or score < best_score - 1e-12:
                best_start, best_score = start, score
        starts[index] = best_start
    return starts


def optimization_options(
    house: Household, change: ScheduleChange, carbon_curve: list[float], rates: list[float]
) -> list[Option]:
    """The Cheapest, Balanced and Cleanest schedules with their cost and CO2 impact."""
    options = []
    for goal, weight in GOALS.items():
        starts = optimize_change(house, change, carbon_curve, weight, rates)
        money, co2 = _evaluate(house, change, starts, carbon_curve, rates)
        options.append(Option(goal, starts, money, co2))
    return options
