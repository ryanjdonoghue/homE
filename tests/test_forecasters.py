"""Forecaster interface, band sanity, and 'beats naive' on a time-based split."""

import numpy as np
import pandas as pd
import pytest

from demand.providers import SimulatedProvider
from demand.simulator import load_history
from forecast.base import MAX_HORIZON_HOURS
from forecast.baseline import RegressionForecaster
from forecast.evaluate import mape
from forecast.gbm import GradientBoostingForecaster
from forecast.naive import NaiveForecaster

TRAIN = ("2021-01-01", "2023-01-01")
CAL = ("2023-01-01", "2023-07-01")
TEST = ("2023-07-01", "2024-01-01")
CONTEXT = pd.Timedelta(hours=24 * 21)


def _slice(df: pd.DataFrame, lo: str, hi: str) -> pd.DataFrame:
    return df.loc[(df.index >= pd.Timestamp(lo, tz="UTC")) & (df.index < pd.Timestamp(hi, tz="UTC"))]


@pytest.fixture(scope="module")
def setup():
    history = load_history()
    train, cal, test = _slice(history, *TRAIN), _slice(history, *CAL), _slice(history, *TEST)
    cal_ctx = pd.concat([train.iloc[-504:], cal])
    test_ctx = pd.concat([cal.iloc[-504:], test])
    models = {
        "naive24": NaiveForecaster(24),
        "naive168": NaiveForecaster(168),
        "regression": RegressionForecaster(),
        "gbm": GradientBoostingForecaster(),
    }
    out = {}
    for name, model in models.items():
        model.fit(train).calibrate(cal_ctx, cal.index)
        out[name] = model.predict_frame(test_ctx, test.index)
    return out, test, models


def test_band_is_ordered_and_brackets_point(setup):
    forecasts, _, _ = setup
    for name, fc in forecasts.items():
        frame = fc.to_frame().dropna()
        assert (frame["lower"] < frame["point"]).all(), name
        assert (frame["point"] < frame["upper"]).all(), name


def test_models_beat_naive_on_held_out_period(setup):
    forecasts, test, _ = setup
    ok = test["demand_mw"].notna()
    for fc in forecasts.values():
        ok &= fc.point.notna()
    errs = {name: mape(test["demand_mw"][ok], fc.point[ok]) for name, fc in forecasts.items()}
    assert errs["regression"] < errs["naive168"]
    assert errs["gbm"] < errs["naive24"]
    assert errs["gbm"] < errs["regression"]


def test_band_coverage_is_reasonable(setup):
    forecasts, test, _ = setup
    fc = forecasts["gbm"]
    actual = test["demand_mw"]
    ok = actual.notna()
    covered = ((actual >= fc.lower) & (actual <= fc.upper))[ok].mean()
    assert 0.8 < covered < 0.99  # nominal 0.90


def _flat_temp_forecast(model, day: str, temp_c: float) -> pd.Series:
    index = pd.date_range(pd.Timestamp(day, tz="UTC") - pd.Timedelta(days=2), periods=72, freq="h")
    data = pd.DataFrame({"temp_c": temp_c, "demand_mw": np.nan}, index=index)
    return model.predict_point(data, index[-24:])


def test_regression_responds_to_extreme_temperatures_physically(setup):
    _, _, models = setup
    reg = models["regression"]
    # Same weekday, same season-ish: extreme temperatures must raise load vs a mild day.
    assert _flat_temp_forecast(reg, "2023-01-18", -8).mean() > 1.10 * _flat_temp_forecast(reg, "2023-01-18", 10).mean()
    assert _flat_temp_forecast(reg, "2023-07-19", 34).mean() > 1.10 * _flat_temp_forecast(reg, "2023-07-19", 20).mean()


def test_predict_via_provider_and_horizon_limits(setup):
    _, _, models = setup
    gbm = models["gbm"]
    start = pd.Timestamp("2026-07-10 00:00", tz="UTC")
    fc = gbm.predict("PJM", start, 48, provider=SimulatedProvider(seed=3))
    assert len(fc.point) == 48 and fc.index[0] == start and fc.source == "simulated"
    assert fc.point.notna().all() and (fc.lower < fc.upper).all()
    with pytest.raises(ValueError):
        gbm.predict("PJM", start, MAX_HORIZON_HOURS + 1, provider=SimulatedProvider())
    with pytest.raises(ValueError):
        gbm.predict("NYISO", start, 24, provider=SimulatedProvider())


def test_forecast_does_not_peek_at_the_future(setup):
    """Changing observed demand at/after the origin must not change the forecast."""
    _, _, models = setup
    gbm = models["gbm"]
    start = pd.Timestamp("2026-07-10", tz="UTC")
    series = SimulatedProvider(seed=3).get_series("PJM", start - pd.Timedelta(days=21), start + pd.Timedelta(hours=24))
    data = series.data.copy()
    index = pd.date_range(start, periods=24, freq="h")
    a = gbm.predict_frame(data.assign(demand_mw=data.demand_mw.where(data.index < start)), index).point
    b = gbm.predict_frame(data, index).point  # future demand left in place
    np.testing.assert_allclose(a.to_numpy(), b.to_numpy())


def test_unfitted_band_raises():
    with pytest.raises(RuntimeError):
        NaiveForecaster(24).band(pd.Series([1.0], index=pd.date_range("2026-01-01", periods=1, tz="UTC", freq="h")))
