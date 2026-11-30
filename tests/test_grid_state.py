import pandas as pd
import pytest

from demand.history import load_history
from forecast.gbm import GradientBoostingForecaster
from core.grid_state import build_grid_state
from forecast.service import get_default_rate_fn
from history_provider import HistoryProvider


@pytest.fixture(scope="module")
def state():
    history = load_history()
    train = history.loc[history.index < pd.Timestamp("2025-01-01", tz="UTC")]
    model = GradientBoostingForecaster(max_iter=60).fit(train)
    cal = history.loc[(history.index >= pd.Timestamp("2024-06-01", tz="UTC")) & (history.index < pd.Timestamp("2025-01-01", tz="UTC"))]
    model.calibrate(history.loc[history.index >= pd.Timestamp("2024-05-01", tz="UTC")], cal.index)
    return build_grid_state(HistoryProvider(), model, now=pd.Timestamp("2026-07-15 21:30", tz="UTC"), rate_fn=get_default_rate_fn())


def test_state_is_coherent(state):
    assert state.now == pd.Timestamp("2026-07-15 21:00", tz="UTC")
    assert state.source == "live"
    assert len(state.forecast.point) == 48 and len(state.day_forecast.point) == 24
    assert state.level in ("normal", "elevated", "strained") and 0 <= state.fraction <= 1
    assert state.observed.index.max() < state.now
    assert len(state.demand_by_hour) == 24 and len(state.rates) == 24


def test_price_curve_is_priced_from_forecast_demand(state):
    assert len(state.rates) == 24 and min(state.rates) > 0
    assert max(state.rates) > min(state.rates)  # the price moves with forecast demand
    assert state.rates[state.demand_by_hour.index(max(state.demand_by_hour))] >= sum(state.rates) / 24
    assert state.local_hour == 17


def test_summer_peak_is_in_the_afternoon_or_evening(state):
    assert any(13 <= h <= 21 for h in state.peak_hours)


@pytest.mark.parametrize("day", ["2025-11-02", "2026-03-08"])  # the 25-hour and the 23-hour day
def test_clock_change_days_still_give_a_full_24_hour_curve(day):
    history = load_history()
    model = GradientBoostingForecaster(max_iter=60).fit(history.loc[history.index < pd.Timestamp("2025-01-01", tz="UTC")])
    cal = history.loc[(history.index >= pd.Timestamp("2024-06-01", tz="UTC")) & (history.index < pd.Timestamp("2025-01-01", tz="UTC"))]
    model.calibrate(history.loc[history.index >= pd.Timestamp("2024-05-01", tz="UTC")], cal.index)
    state = build_grid_state(HistoryProvider(), model, now=pd.Timestamp(day, tz="UTC") + pd.Timedelta(hours=10), rate_fn=get_default_rate_fn())
    assert len(state.demand_by_hour) == 24 and len(state.rates) == 24 and min(state.rates) > 0
