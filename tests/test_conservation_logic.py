"""Price curve from demand, grid stress, shift effects, progress/streaks, optimizer rate curve."""

from datetime import date

import numpy as np
import pandas as pd
import pytest

from core import progress
from demand.pricing import hourly_profile, rate_curve_from_demand
from demand.stress import seasonal_thresholds, shift_effect, stress_fraction, stress_level
from core.home_changes import CHANGES
from core.impact import RATE_USD_PER_KWH, financial_impact
from core.load_model import baseline_household
from core.optimize import optimization_options


def test_rate_curve_keeps_levels_and_follows_demand_rank():
    demand = [80 + (h % 12) * 3 + (h // 12) for h in range(24)]
    rates = rate_curve_from_demand(demand)
    assert sorted(rates) == sorted(RATE_USD_PER_KWH)  # same levels, same average
    assert rates[int(np.argmax(demand))] == max(RATE_USD_PER_KWH)
    assert rates[int(np.argmin(demand))] == min(RATE_USD_PER_KWH)
    order = np.argsort(demand, kind="stable")
    assert all(rates[a] <= rates[b] for a, b in zip(order, order[1:]))  # monotone in demand


def test_rate_curve_from_the_reference_shape_reproduces_the_table():
    # Demand shaped exactly like the table -> the table comes back unchanged.
    assert rate_curve_from_demand(list(RATE_USD_PER_KWH)) == pytest.approx(RATE_USD_PER_KWH)


def test_rate_curve_validates_length():
    with pytest.raises(ValueError):
        rate_curve_from_demand([1.0] * 23)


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


def test_shift_effect_counts_only_peak_hours():
    demand = [100.0] * 24
    for h in (17, 18, 19, 20):
        demand[h] = 150.0
    before = [0.5] * 24
    after = list(before)
    for h in (17, 18, 19, 20):
        before[h] = 2.0
        after[h] = 0.5
    after[2] += 1.5  # energy moved overnight
    effect = shift_effect(demand, before, after)
    assert effect.peak_hours == [17, 18, 19, 20]
    assert effect.peak_kw_avoided == pytest.approx(1.5)
    assert effect.kwh_moved_out_of_peak == pytest.approx(6.0)
    assert effect.avoided_mw_if_homes(100_000) == pytest.approx(150.0)


def test_progress_logging_streak_and_overwrite(tmp_path):
    path = tmp_path / "p.json"
    log = {}
    for day in (date(2026, 11, 1), date(2026, 11, 2), date(2026, 11, 3)):
        log = progress.log_day(day, progress.DayEntry(2.0, 1.0, 0.5, 0.1), path)
    log = progress.log_day(date(2026, 11, 3), progress.DayEntry(2.0, 1.0, 0.5, 0.1), path)  # re-click
    assert len(log) == 3 and progress.totals(log).kwh_shifted == pytest.approx(6.0)
    assert progress.current_streak(log, date(2026, 11, 3), 1.5) == 3
    assert progress.current_streak(log, date(2026, 11, 4), 1.5) == 3  # today not logged yet: streak survives
    assert progress.current_streak(log, date(2026, 11, 5), 1.5) == 0  # a missed day ends it
    assert progress.current_streak(log, date(2026, 11, 3), 2.5) == 0  # goal not met
    assert progress.load(path) == log  # persisted


def test_progress_load_tolerates_missing_or_corrupt_file(tmp_path):
    assert progress.load(tmp_path / "none.json") == {}
    bad = tmp_path / "bad.json"
    bad.write_text("not json")
    assert progress.load(bad) == {}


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


def test_fallback_carbon_curve_rises_with_demand_and_stays_in_range():
    from demand.pricing import FALLBACK_CARBON_RANGE_LB_PER_KWH as RANGE, fallback_carbon_curve

    demand = [80.0 + h for h in range(24)]
    curve = fallback_carbon_curve(demand)
    assert min(curve) == pytest.approx(RANGE[0]) and max(curve) == pytest.approx(RANGE[1])
    assert curve == sorted(curve)
    assert fallback_carbon_curve([5.0] * 24) == pytest.approx([sum(RANGE) / 2] * 24)


# ---- emission factors: cited coefficient x cited heat rate ----------------------------------------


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
