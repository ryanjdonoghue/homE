import pandas as pd
import pytest

from demand.history import load_history
from forecast.gbm import GradientBoostingForecaster
from core.grid_state import build_grid_state
from core.impact import RATE_USD_PER_KWH
from history_provider import HistoryProvider


@pytest.fixture(scope="module")
def state():
    history = load_history()
    train = history.loc[history.index < pd.Timestamp("2025-01-01", tz="UTC")]
    model = GradientBoostingForecaster(max_iter=60).fit(train)
    cal = history.loc[(history.index >= pd.Timestamp("2024-06-01", tz="UTC")) & (history.index < pd.Timestamp("2025-01-01", tz="UTC"))]
    model.calibrate(history.loc[history.index >= pd.Timestamp("2024-05-01", tz="UTC")], cal.index)
    return build_grid_state(HistoryProvider(), model, now=pd.Timestamp("2026-07-15 21:30", tz="UTC"))


def test_state_is_coherent(state):
    assert state.now == pd.Timestamp("2026-07-15 21:00", tz="UTC")
    assert state.source == "live"
    assert len(state.forecast.point) == 48 and len(state.day_forecast.point) == 24
    assert state.level in ("normal", "elevated", "strained") and 0 <= state.fraction <= 1
    assert state.observed.index.max() < state.now
    assert len(state.demand_by_hour) == 24 and len(state.rates) == 24


def test_price_curve_keeps_levels_but_follows_forecast(state):
    assert sorted(state.rates) == pytest.approx(sorted(RATE_USD_PER_KWH))
    peak = max(state.demand_by_hour)
    top_hours = [h for h in range(24) if state.demand_by_hour[h] == peak]  # forecasts can tie; any tied hour may win
    assert max(state.rates[h] for h in top_hours) == max(RATE_USD_PER_KWH)
    assert set(top_hours) & set(state.peak_hours) and state.local_hour == 17


def test_summer_peak_is_in_the_afternoon_or_evening(state):
    assert any(13 <= h <= 21 for h in state.peak_hours)
