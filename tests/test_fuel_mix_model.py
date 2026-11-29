"""The demand-response model: slopes are recovered, predictions are yesterday + slope x demand change."""

import numpy as np
import pandas as pd
import pytest

from core.impact import EMISSIONS_LB_PER_MWH as E
from forecast.fuel_mix import FUELS, DemandResponse, intensity_from_mix

INDEX = pd.date_range("2025-01-01", periods=24 * 40, freq="h", tz="UTC")


def synthetic():
    """Demand wanders; gas takes 60% and coal 30% of every change; the rest are flat."""
    rng = np.random.default_rng(0)
    demand = pd.Series(90_000 + np.cumsum(rng.normal(0, 800, len(INDEX))), index=INDEX)
    mix = pd.DataFrame(0.0, index=INDEX, columns=list(FUELS))
    mix["NG"] = 20_000 + 0.6 * demand
    mix["COL"] = 5_000 + 0.3 * demand
    mix["NUC"] = 30_000.0
    return demand, mix


def test_slopes_are_recovered():
    demand, mix = synthetic()
    slopes = DemandResponse().fit(demand, mix).slopes
    assert slopes["NG"] == pytest.approx(0.6, abs=1e-6) and slopes["COL"] == pytest.approx(0.3, abs=1e-6)
    assert slopes["NUC"] == pytest.approx(0.0, abs=1e-6)


def test_prediction_is_yesterday_plus_slope_times_demand_change():
    demand, mix = synthetic()
    model = DemandResponse().fit(demand, mix)
    target = demand.iloc[-24:] + 2_000  # a day 2 GW busier than the real one
    out = model.predict_mix(target, demand, mix)
    yesterday = mix.shift(24).iloc[-24:]
    change = target - demand.shift(24).iloc[-24:]
    assert out["NG"].to_numpy() == pytest.approx((yesterday["NG"] + 0.6 * change).to_numpy())
    assert out["NUC"].to_numpy() == pytest.approx(30_000.0)


def test_busier_day_is_dirtier_and_quieter_day_is_cleaner():
    demand, mix = synthetic()
    model = DemandResponse().fit(demand, mix)
    base = demand.iloc[-24:]
    higher = model.predict_intensity(base + 3_000, demand, mix)
    lower = model.predict_intensity(base - 3_000, demand, mix)
    assert (higher > lower).all()  # more demand pulls in more gas and coal, with the same nuclear


def test_hours_whose_yesterday_is_unobserved_are_nan():
    demand, mix = synthetic()
    model = DemandResponse().fit(demand, mix)
    assert model.predict_mix(demand.iloc[:24], demand, mix).isna().all().all()  # nothing exists 24 h before the first day


def test_intensity_from_mix_uses_the_published_factors():
    mix = pd.DataFrame({"NG": [100.0], "COL": [100.0], "NUC": [200.0], "OTH": [400.0]})
    assert intensity_from_mix(mix).iloc[0] == pytest.approx((100 * E["NG"] + 100 * E["COL"]) / 400 / 1000)
    assert np.isnan(intensity_from_mix(pd.DataFrame({"OTH": [5.0]})).iloc[0])  # nothing counted -> no value
