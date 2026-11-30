"""Retail price curve, grid stress, shift effects, optimizer rate curve."""

import numpy as np
import pandas as pd
import pytest

from demand.pricing import MAX_SEVERITY, MIN_SEVERITY, OFFPEAK_USD_PER_KWH, PEAK_GAP_USD_PER_KWH, hourly_profile, retail_rates
from demand.stress import seasonal_thresholds, stress_fraction, stress_level
from core.home_changes import CHANGES
from core.impact import RATE_USD_PER_KWH, financial_impact
from core.load_model import baseline_household
from core.optimize import optimization_options


def test_retail_rates_span_the_tariff_gap_on_a_typical_day_and_scale_with_severity():
    idx = pd.date_range("2026-07-01 04:00", periods=24, freq="h", tz="UTC")
    wholesale = pd.Series(np.arange(24) * 1.0 + 30, index=idx)  # a 23 $/MWh swing
    typical = retail_rates(wholesale, "America/New_York", reference_gap_usd_per_mwh=23.0)
    assert min(typical) == pytest.approx(OFFPEAK_USD_PER_KWH) and max(typical) == pytest.approx(OFFPEAK_USD_PER_KWH + PEAK_GAP_USD_PER_KWH)
    calm = retail_rates(wholesale, "America/New_York", reference_gap_usd_per_mwh=230.0)  # a swing 10x smaller than usual
    assert max(calm) - min(calm) == pytest.approx(PEAK_GAP_USD_PER_KWH * MIN_SEVERITY)
    busy = retail_rates(wholesale, "America/New_York", reference_gap_usd_per_mwh=2.3)
    assert max(busy) - min(busy) == pytest.approx(PEAK_GAP_USD_PER_KWH * MAX_SEVERITY)
    assert retail_rates(pd.Series(40.0, index=idx), "America/New_York", 23.0) == [OFFPEAK_USD_PER_KWH] * 24


def test_hourly_profile_maps_to_local_hours():
    idx = pd.date_range("2026-07-01 04:00", periods=24, freq="h", tz="UTC")  # 00:00 EDT start
    profile = hourly_profile(pd.Series(range(24), index=idx, dtype=float), "America/New_York")
    assert profile[0] == 0.0 and profile[23] == 23.0


def test_stress_levels_and_fraction():
    history = pd.Series(
        np.arange(1000, dtype=float), index=pd.date_range("2020-07-01", periods=1000, freq="h", tz="UTC")
    )
    thresholds = seasonal_thresholds(history, 7)
    assert thresholds[0] < thresholds[1]
    assert stress_level(0, thresholds) == "normal"
    assert stress_level(thresholds[0] + 1, thresholds) == "elevated"
    assert stress_level(thresholds[1] + 1, thresholds) == "strained"
    assert stress_fraction(thresholds[1] * 2, thresholds, 0.0) == 1.0
    assert stress_fraction(-5, thresholds, 0.0) == 0.0


def test_financial_impact_requires_a_rate_curve():
    base = baseline_household().hourly_load_kw()
    with pytest.raises(TypeError):
        financial_impact(base, base)  # no silent fall-back to a static table


def test_optimizer_follows_a_custom_rate_curve():
    house = baseline_household()
    change = next(c for c in CHANGES if c.name == "EV charger") if any(c.name == "EV charger" for c in CHANGES) else CHANGES[0]
    cheap_at_3pm = [0.40] * 24
    cheap_at_3pm[14] = cheap_at_3pm[15] = cheap_at_3pm[16] = 0.05
    carbon = [0.5] * 24
    cheapest = next(o for o in optimization_options(house, change, carbon, cheap_at_3pm) if o.goal == "Cheapest")
    default = next(o for o in optimization_options(house, change, carbon, RATE_USD_PER_KWH) if o.goal == "Cheapest")
    assert cheapest.starts != default.starts or cheapest.money["savings_usd"] != default.money["savings_usd"]
    assert cheapest.money["savings_usd"] >= 0


def test_emission_factors_are_coefficient_times_heat_rate():
    from core.impact import EMISSIONS_LB_PER_MWH as E

    assert E["COL"] == pytest.approx(211.63 * 10.647)  # 2,253 lb/MWh
    assert E["NG"] == pytest.approx(116.65 * 7.781)  # 908 lb/MWh
    assert E["OIL"] == pytest.approx(163.45 * 10.969)
    assert all(E[f] == 0.0 for f in ("NUC", "WAT", "SUN", "WND", "SNB", "WNB"))


def test_carbon_intensity_weights_by_generation_and_skips_uncounted_fuels():
    from core.impact import EMISSIONS_LB_PER_MWH as E, _carbon_intensity_lb_per_kwh as ci, uncounted_share

    mix = {"NG": 100.0, "COL": 100.0, "NUC": 200.0, "OTH": 400.0, "PS": 50.0}
    # Only NG, COL and NUC count: (908 + 2253 + 0) / 400 MWh, in lb/kWh. OTH and PS are left out, not guessed.
    assert ci(mix) == pytest.approx((100 * E["NG"] + 100 * E["COL"]) / 400 / 1000)
    assert uncounted_share(mix) == pytest.approx(450 / 850)
    assert ci({"OTH": 10.0}) == 0.0 and uncounted_share({}) == 0.0
