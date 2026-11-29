import pytest

from ui.analogies import analogize
from core.home_changes import CHANGES
from core.load_model import baseline_household
from core.impact import RATE_USD_PER_KWH
from core.optimize import optimization_options

# Dirtiest in the evening, cleanest mid-day, so cheapest and cleanest differ.
CARBON_CURVE = [0.9, 0.9, 0.9, 0.9, 0.9, 0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.4,
                0.4, 0.4, 0.5, 0.6, 0.8, 1.0, 1.2, 1.2, 1.1, 1.0, 0.95, 0.9]


@pytest.mark.parametrize("change", CHANGES, ids=lambda c: c.name)
def test_options_conserve_energy_and_order_goals(change):
    house = baseline_household()
    base_total = sum(house.hourly_load_kw())
    options = {o.goal: o for o in optimization_options(house, change, CARBON_CURVE, RATE_USD_PER_KWH)}
    for option in options.values():
        modified = change.apply(house, option.starts)
        assert sum(modified.hourly_load_kw()) == pytest.approx(base_total)
    assert options["Cheapest"].money["savings_usd"] >= options["Cleanest"].money["savings_usd"] - 1e-9
    assert options["Cleanest"].co2["co2_reduction_lb"] >= options["Cheapest"].co2["co2_reduction_lb"] - 1e-9


def _all_allowed_starts(change):
    """Every combination of start hours the periods allow (the UI and optimizer never go outside them)."""
    combos = [[]]
    for segment in change.segments:
        combos = [c + [start] for c in combos for start in segment.start_hours()]
    return combos


@pytest.mark.parametrize("change", CHANGES, ids=lambda c: c.name)
def test_any_allowed_schedule_conserves_energy_and_power(change):
    house = baseline_household()
    base_total = sum(house.hourly_load_kw())
    rated = change.rated_kw(house)
    for starts in _all_allowed_starts(change):
        modified = change.apply(house, starts)
        assert sum(modified.hourly_load_kw()) == pytest.approx(base_total)
        assert max(change.asset_curve(modified)) == pytest.approx(rated)  # never more than the rating


def test_overlapping_routines_never_exceed_the_rated_power():
    change = next(c for c in CHANGES if c.name == "Lighting")
    house = baseline_household()
    modified = change.apply(house, [18, 17])  # morning routine dropped onto the evening one: outside the periods
    assert max(change.asset_curve(modified)) == pytest.approx(change.rated_kw(house))


def test_each_appliance_has_its_documented_daily_energy():
    """The assumptions in docs/METHODS.md: rated power x hours of use per day."""
    expected = {"ev_charger": 1.4 * 4, "water_heater": 4.5 * 3, "lighting": 0.3 * 6}
    house = baseline_household()
    assert {a.name: a.daily_kwh for a in house.appliances} == pytest.approx(expected)
    assert len(house.appliances) == 3


def test_analogies_never_say_zero():
    for co2, usd in [(0.3, 0.05), (5.0, 2.0), (-2.0, -0.4), (40.0, 8.0)]:
        for line in analogize(co2, usd, 0.9, 0.2):
            assert " 0 " not in line


@pytest.mark.parametrize("change", CHANGES, ids=lambda c: c.name)
def test_optimized_starts_stay_in_their_period(change):
    for option in optimization_options(baseline_household(), change, CARBON_CURVE, RATE_USD_PER_KWH):
        for segment, start in zip(change.segments, option.starts):
            if segment.period:
                lo, hi = segment.period
                assert lo <= start and start + segment.hours <= hi


def test_asset_daily_costs_follow_from_the_assumptions():
    """Cost = energy x the illustrative time-of-use rate at the naive hours. These ranges are model outputs, not
    measurements: the water heater is high because all 13.5 kWh runs in two routines and the evening one sits in
    the app's peak-rate hours."""
    costs = {
        c.name: sum(k * r for k, r in zip(c.asset_curve(baseline_household()), RATE_USD_PER_KWH)) for c in CHANGES
    }
    assert 1.5 <= costs["EV charging"] <= 2.5
    assert 3.5 <= costs["Water heater"] <= 4.5
    assert 0.3 <= costs["Lighting"] <= 0.8
