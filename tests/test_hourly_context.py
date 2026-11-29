"""One hourly context feeds every page, so a schedule costs the same wherever it is shown."""

from pathlib import Path

import pandas as pd
import pytest

from core.contrast import money_view_summary
from core.home_changes import CHANGES
from core.hourly_context import (
    CARBON_FALLBACK,
    CARBON_FROM_MIX,
    CARBON_MODELLED,
    RATES_FROM_DEMAND,
    RATES_STATIC,
    HourlyContext,
    build_hourly_context,
)
from core.impact import EMISSIONS_LB_PER_MWH, RATE_USD_PER_KWH
from core.load_model import baseline_household
from core.optimize import optimization_options
from demand.history import load_history
from forecast.gbm import GradientBoostingForecaster
from core.grid_state import build_grid_state
from history_provider import HistoryProvider

MIX = {hour: {"NG": 100.0, "NUC": 50.0} for hour in range(24)}  # a flat mix of gas and nuclear


@pytest.fixture(scope="module")
def state():
    history = load_history()
    train = history.loc[history.index < pd.Timestamp("2025-01-01", tz="UTC")]
    model = GradientBoostingForecaster(max_iter=60).fit(train)
    cal = history.loc[(history.index >= pd.Timestamp("2024-06-01", tz="UTC")) & (history.index < pd.Timestamp("2025-01-01", tz="UTC"))]
    model.calibrate(history.loc[history.index >= pd.Timestamp("2024-05-01", tz="UTC")], cal.index)
    return build_grid_state(HistoryProvider(), model, now=pd.Timestamp("2026-07-15 21:30", tz="UTC"))


def test_normal_case_uses_demand_shaped_rates_and_live_mix(state):
    ctx = build_hourly_context(state, MIX)
    assert list(ctx.rates) == state.rates and len(ctx.carbon_lb_per_kwh) == 24
    assert (ctx.rate_source, ctx.carbon_source) == (RATES_FROM_DEMAND, CARBON_FROM_MIX)
    assert not ctx.uses_fallback and set(ctx.peak_hours) == set(state.peak_hours)
    assert ctx.carbon_lb_per_kwh[0] == pytest.approx(EMISSIONS_LB_PER_MWH["NG"] * 100 / 150 / 1000)
    assert ctx.uncounted_share == 0.0


def test_no_demand_forecast_falls_back_to_the_reference_table_and_says_so():
    ctx = build_hourly_context(None, MIX)
    assert list(ctx.rates) == RATE_USD_PER_KWH and ctx.rate_source == RATES_STATIC
    assert ctx.demand_mw is None and ctx.peak_hours == () and ctx.uses_fallback


def test_no_fuel_mix_uses_the_labelled_demand_shaped_carbon_curve(state):
    ctx = build_hourly_context(state, None)
    assert ctx.carbon_source == CARBON_FALLBACK and ctx.uses_fallback
    assert 0.75 <= min(ctx.carbon_lb_per_kwh) and max(ctx.carbon_lb_per_kwh) <= 1.05


def test_no_data_at_all_raises():
    with pytest.raises(RuntimeError):
        build_hourly_context(None, None)


def test_curves_must_have_24_hours():
    with pytest.raises(ValueError):
        HourlyContext((0.1,) * 23, (0.5,) * 24, None, (), "r", "c")


@pytest.mark.parametrize("change", CHANGES, ids=lambda c: c.name)
def test_money_view_and_planner_agree_for_the_same_context(state, change):
    """The Money view is the Plan page's Cheapest option, so their dollars must match exactly."""
    ctx = build_hourly_context(state, MIX)
    rates, carbon = list(ctx.rates), list(ctx.carbon_lb_per_kwh)
    house = baseline_household()
    planner = {o.goal: o for o in optimization_options(house, change, carbon, rates)}["Cheapest"]
    summary = money_view_summary(house, change, carbon, rates)
    assert summary["daily_savings_usd"] == pytest.approx(planner.money["savings_usd"])
    assert summary["starts"] == planner.starts
    assert summary["avg_rate"] == pytest.approx(ctx.avg_rate)


def test_money_view_follows_the_rates_it_is_given():
    change = CHANGES[0]
    flat = money_view_summary(baseline_household(), change, [0.5] * 24, [0.2] * 24)
    cheap_at_3pm = [0.4] * 24
    cheap_at_3pm[14] = cheap_at_3pm[15] = cheap_at_3pm[16] = 0.05
    shaped = money_view_summary(baseline_household(), change, [0.5] * 24, cheap_at_3pm)
    assert flat["daily_savings_usd"] == pytest.approx(0.0)
    assert shaped["daily_savings_usd"] > 0


def test_no_page_reads_the_static_rate_table_directly():
    root = Path(__file__).resolve().parents[1]
    for folder in ("app_pages", "ui"):
        for path in (root / folder).glob("*.py"):
            assert "RATE_USD_PER_KWH" not in path.read_text(), f"{path.name} bypasses the hourly context"


# ---- the modelled carbon curve ----------------------------------------------------------------------


def _day_state_and_mix(state):
    from forecast.evaluate_fuel_mix import load_fuel_mix

    return load_fuel_mix().loc[: state.now - pd.Timedelta(hours=1)]  # only what had been published by then


def test_modelled_curve_uses_observed_hours_and_the_demand_response_for_the_rest(state):
    from core.hourly_context import CARBON_MODELLED, modelled_carbon_curve
    from forecast.evaluate_fuel_mix import load_fuel_mix
    from forecast.fuel_mix import DemandResponse, intensity_from_mix

    history = load_history()
    response = DemandResponse().fit(history["demand_mw"], load_fuel_mix().reindex(history.index))
    mix = _day_state_and_mix(state)
    curve, n_observed = modelled_carbon_curve(state, mix, response)
    assert len(curve) == 24 and all(0.3 < v < 1.3 for v in curve) and n_observed > 0
    ctx = build_hourly_context(state, MIX, mix, response)
    assert CARBON_MODELLED[1:] in ctx.carbon_source and list(ctx.carbon_lb_per_kwh) == curve
    assert f"{n_observed} h already published" in ctx.carbon_source
    # an hour already observed keeps its observed value, whatever the forecast demand
    day = state.day_forecast.point.index
    observed = intensity_from_mix(mix.reindex(day))
    first_past = observed.first_valid_index()
    local_hour = first_past.tz_convert("America/New_York").hour
    assert curve[local_hour] == pytest.approx(observed[first_past])


def test_modelled_curve_rises_with_forecast_demand_for_hours_still_to_come(state):
    from dataclasses import replace

    from core.hourly_context import modelled_carbon_curve
    from forecast.evaluate_fuel_mix import load_fuel_mix
    from forecast.fuel_mix import DemandResponse

    history = load_history()
    response = DemandResponse().fit(history["demand_mw"], load_fuel_mix().reindex(history.index))
    mix = _day_state_and_mix(state)
    busier = replace(state, day_forecast=replace(state.day_forecast, point=state.day_forecast.point + 5_000))
    (base, _), (high, _) = modelled_carbon_curve(state, mix, response), modelled_carbon_curve(busier, mix, response)
    last_seen = mix.index.max().tz_convert("America/New_York").hour
    ahead = [h for h in range(last_seen + 1, 24)]
    assert ahead and all(high[h] > base[h] for h in ahead)
    assert all(high[h] == pytest.approx(base[h]) for h in range(0, last_seen + 1))  # past hours do not move


def test_missing_recent_mix_falls_back_to_the_observed_curve(state):
    from core.hourly_context import CARBON_FROM_MIX

    ctx = build_hourly_context(state, MIX, None, None)
    assert ctx.carbon_source == CARBON_FROM_MIX


def test_when_nothing_today_is_published_yet_the_label_says_so(state):
    """PJM's fuel mix runs about a day behind: with only data up to a day before, no hour of today is observed."""
    from forecast.evaluate_fuel_mix import load_fuel_mix
    from forecast.fuel_mix import DemandResponse

    history = load_history()
    response = DemandResponse().fit(history["demand_mw"], load_fuel_mix().reindex(history.index))
    day_start = state.day_forecast.point.index[0]
    stale = load_fuel_mix().loc[: day_start - pd.Timedelta(hours=1)]  # nothing from today's local day yet
    ctx = build_hourly_context(state, MIX, stale, response)
    assert ctx.carbon_source == CARBON_MODELLED
