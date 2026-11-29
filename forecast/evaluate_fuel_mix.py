"""Does demand predict carbon intensity? A time-split test of the demand response model (forecast/fuel_mix.py).

Split (strictly later each time, no shuffling), same as the demand evaluation:
  fit   2019-01-01 .. 2023-12-31   estimate each fuel's response to a change in demand
  test  2025-01-01 .. end of data  (2024 is not scored)
The model is scored with two demand inputs: observed demand (the best case) and our own day-ahead demand forecast
with forecast weather (what the live app has). Other curves need no demand at all:
  yesterday       the intensity at the same hour 24 h earlier (what the app showed before this model)
  recent_typical  the mean intensity at that local hour over days -35..-7
Besides error it scores the decision the app helps with: pick the lowest-intensity window of a given length in a
local day from each curve, then look at the intensity that window actually had, against the best possible window
and a fixed evening start.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from demand.features import local_calendar
from demand.history import load_history
from demand.types import REGIONS
from forecast.evaluate import TRAIN_END, split_history, with_weather
from forecast.fuel_mix import DemandResponse, intensity_from_mix
from forecast.gbm import GradientBoostingForecaster
from pathlib import Path

MIX_PATH = Path(__file__).resolve().parents[1] / "demand" / "history" / "pjm_fuel_mix.csv"
TEST_START = pd.Timestamp("2025-01-01", tz="UTC")
WINDOW_HOURS = (2, 4)
EVENING_START = 18  # the naive evening start used elsewhere in the app


def load_fuel_mix(path: Path = MIX_PATH) -> pd.DataFrame:
    return pd.read_csv(path, index_col=0, parse_dates=True)


def forecast_demand(history: pd.DataFrame) -> pd.Series:
    """Our GBM's day-ahead demand for the test period, fed forecast temperature (as the live app is)."""
    splits = split_history(history)
    model = GradientBoostingForecaster().fit(splits.train)
    context = pd.concat([splits.calibration.iloc[-24 * 21 :], splits.test])
    return model.predict_point(with_weather(context, "forecast"), splits.test.index).rename("demand_forecast")


def _recent_typical(intensity: pd.Series, tz: str) -> pd.Series:
    """Mean intensity at the same local hour over the 28 days that end 7 days before each hour."""
    hour = local_calendar(intensity.index, tz)["hour"]
    out = pd.Series(np.nan, index=intensity.index)
    for h in range(24):
        series = intensity[hour == h]
        out[hour == h] = series.rolling(28, min_periods=7).mean().shift(7)
    return out


def _window_regret(curves: dict[str, pd.Series], actual: pd.Series, tz: str, hours: int) -> pd.DataFrame:
    """For each curve, the actual mean intensity of the window it would choose, averaged over complete local days."""
    local = actual.index.tz_convert(tz)
    days = pd.Series(local.date, index=actual.index)
    rows = {name: [] for name in [*curves, "best_possible", f"fixed_{EVENING_START}h"]}
    for _, idx in days.groupby(days).groups.items():
        if len(idx) != 24 or any(c.loc[idx].isna().any() for c in curves.values()) or actual.loc[idx].isna().any():
            continue
        act = actual.loc[idx].to_numpy()
        means = lambda v: np.array([v[s : s + hours].mean() for s in range(0, 24 - hours + 1)])
        act_means = means(act)
        for name, curve in curves.items():
            rows[name].append(act_means[int(np.argmin(means(curve.loc[idx].to_numpy())))])
        rows["best_possible"].append(act_means.min())
        rows[f"fixed_{EVENING_START}h"].append(act_means[EVENING_START])
    return pd.DataFrame({name: pd.Series(vals).mean() for name, vals in rows.items()}, index=[f"{hours}h_window"]).T


def evaluate_fuel_mix(history: pd.DataFrame | None = None, mix: pd.DataFrame | None = None):
    """(accuracy table, window table, response slopes, mean test intensity, mean within-day swing)."""
    history = load_history() if history is None else history
    mix = load_fuel_mix() if mix is None else mix
    tz = REGIONS["PJM"].timezone
    demand = history["demand_mw"]
    mix = mix.reindex(history.index)
    model = DemandResponse().fit(demand.loc[demand.index < TRAIN_END], mix.loc[mix.index < TRAIN_END])

    test_idx = history.index[history.index >= TEST_START]
    actual = intensity_from_mix(mix)
    obs_demand = demand.loc[test_idx]
    fc_demand = forecast_demand(history)
    curves = {
        "demand_response_observed_demand": model.predict_intensity(obs_demand, demand, mix).reindex(test_idx),
        "demand_response_forecast_demand": model.predict_intensity(fc_demand, demand, mix).reindex(test_idx),
        "yesterday": actual.shift(24).reindex(test_idx),
        "recent_typical": _recent_typical(actual, tz).reindex(test_idx),
    }
    truth = actual.reindex(test_idx)
    ok = truth.notna()
    for c in curves.values():
        ok &= c.notna()
    truth_ok = truth[ok]
    day = pd.Series(truth_ok.index.tz_convert(tz).date, index=truth_ok.index)
    # Hours where demand is not what it was yesterday are where persistence has nothing to say.
    shifted = (demand.reindex(test_idx) / demand.shift(24).reindex(test_idx) - 1)[ok].abs() > 0.05

    rows = []
    for name, curve in curves.items():
        c = curve[ok]
        err = c - truth_ok
        shape = lambda s: s - s.groupby(day).transform("mean")  # the shape inside each day, level removed
        rows.append(
            {
                "curve": name,
                "MAE_lb_per_kwh": err.abs().mean(),
                "MAE_%_of_mean": 100 * err.abs().mean() / truth_ok.mean(),
                "MAE_when_demand_5pct_off_yesterday": err[shifted].abs().mean(),
                "bias_lb_per_kwh": err.mean(),
                "within_day_corr": float(np.corrcoef(shape(c), shape(truth_ok))[0, 1]),
                "n_hours": int(ok.sum()),
            }
        )
    accuracy = pd.DataFrame(rows).set_index("curve")
    windows = pd.concat([_window_regret(curves, truth, tz, h) for h in WINDOW_HOURS], axis=1)
    spread = float((truth_ok.groupby(day).max() - truth_ok.groupby(day).min()).mean())
    return accuracy, windows, model.slopes, float(truth_ok.mean()), spread


def demand_intensity_link(history: pd.DataFrame | None = None, mix: pd.DataFrame | None = None) -> pd.Series:
    """How tightly intensity follows demand, over all hours with both. Each hour is compared with its own typical
    value (same local hour, month and year) so that season and time of day are removed. Exploratory, not held out."""
    history = load_history() if history is None else history
    mix = load_fuel_mix() if mix is None else mix
    tz = REGIONS["PJM"].timezone
    frame = pd.concat([history["demand_mw"], intensity_from_mix(mix.reindex(history.index)).rename("ci")], axis=1).dropna()
    local = frame.index.tz_convert(tz)
    keys = [frame.index.year, local.month, local.hour]
    group = frame.groupby(keys)
    rel_demand = frame["demand_mw"] / group["demand_mw"].transform("mean") - 1
    ci_dev = frame["ci"] - group["ci"].transform("mean")
    out = {"corr_all": float(np.corrcoef(rel_demand, ci_dev)[0, 1]), "slope_per_10pct_all": float(np.polyfit(rel_demand, ci_dev, 1)[0] * 0.1)}
    for name, months in {"winter": (12, 1, 2), "spring": (3, 4, 5), "summer": (6, 7, 8), "fall": (9, 10, 11)}.items():
        sel = np.isin(local.month, months)
        out[f"slope_per_10pct_{name}"] = float(np.polyfit(rel_demand[sel], ci_dev[sel], 1)[0] * 0.1)
    top = frame["demand_mw"] >= frame["demand_mw"].quantile(0.95)
    out["mean_ci_busiest_5pct_hours"] = float(frame.loc[top, "ci"].mean())
    out["mean_ci_all_hours"] = float(frame["ci"].mean())
    return pd.Series(out)
