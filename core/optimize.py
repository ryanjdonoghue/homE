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
    grid_gw: float | None = None  # forecast grid demand the appliance's energy is drawn against (kWh-weighted, GW)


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


def grid_demand_gw(load_kwh: list[float], demand_mw: list[float] | None) -> float | None:
    """Forecast grid demand (GW) averaged over the hours a load draws power, weighted by kWh: how stressed the grid
    is when this schedule uses its energy. Lower means the load sits in quieter hours."""
    total = sum(load_kwh)
    if demand_mw is None or total <= 0:
        return None
    return sum(k * d for k, d in zip(load_kwh, demand_mw)) / total / 1000


def optimization_options(
    house: Household,
    change: ScheduleChange,
    carbon_curve: list[float],
    rates: list[float],
    demand_mw: list[float] | None = None,
) -> list[Option]:
    """The Cheapest, Balanced and Cleanest schedules with their cost, CO2 and grid-demand impact."""
    options = []
    for goal, weight in GOALS.items():
        starts = optimize_change(house, change, carbon_curve, weight, rates)
        money, co2 = _evaluate(house, change, starts, carbon_curve, rates)
        gw = grid_demand_gw(change.asset_curve(change.apply(house, starts)), demand_mw)
        options.append(Option(goal, starts, money, co2, gw))
    return options


def whole_house_options(
    house: Household,
    changes: list[ScheduleChange],
    carbon_curve: list[float],
    rates: list[float],
    demand_mw: list[float] | None = None,
) -> dict[str, dict]:
    """Per goal, all appliances scheduled for that goal together: the whole-house cost, CO2 and grid demand.
    Appliances draw separate hours, so each one's best schedule combines with the others' (see optimize_change)."""
    result = {}
    for goal in GOALS:
        scheduled = house
        for change in changes:
            option = next(o for o in optimization_options(house, change, carbon_curve, rates) if o.goal == goal)
            scheduled = change.apply(scheduled, option.starts)
        curve, base = scheduled.hourly_load_kw(), house.hourly_load_kw()
        result[goal] = {
            "money": financial_impact(base, curve, rates),
            "co2": environmental_impact(base, curve, carbon_curve),
            "grid_gw": grid_demand_gw(curve, demand_mw),
            "curve": curve,
        }
    return result
