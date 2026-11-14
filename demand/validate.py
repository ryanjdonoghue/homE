"""Statistical comparison of simulated vs. historical demand (used by tests and the script)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from demand.simulator import Simulator, load_history
from demand.types import REGIONS

QUANTILES = (0.01, 0.1, 0.5, 0.9, 0.99, 0.999)


def _acf(x: pd.Series, lag: int) -> float:
    """Autocorrelation of the series with its own `lag`-shifted self (NaN pairs dropped)."""
    return float(x.corr(x.shift(lag)))


def summarize(df: pd.DataFrame, tz: str) -> dict:
    """Distribution statistics of an hourly ``demand_mw`` series."""
    demand = df["demand_mw"]
    local = demand.index.tz_convert(tz)
    season = pd.Series(local.month.map(lambda m: "summer" if m in (6, 7, 8) else "winter" if m in (12, 1, 2) else "shoulder"), index=demand.index)
    profile = {
        name: (demand[season == name].groupby(local.hour[season.to_numpy() == name]).mean() / demand[season == name].mean())
        for name in ("summer", "winter", "shoulder")
    }
    daily = demand.groupby(local.date)
    pv = (daily.max() / daily.min()).dropna()
    # Deseasonalize before the ACF? No: raw ACF is what a user of the series sees.
    return {
        "profile": {k: v.to_numpy() for k, v in profile.items()},
        "peak_valley_mean": float(pv.mean()),
        "peak_valley_p90": float(pv.quantile(0.9)),
        "acf": {lag: _acf(demand, lag) for lag in (1, 24, 168)},
        "quantiles": {q: float(demand.quantile(q)) for q in QUANTILES},
        "mean": float(demand.mean()),
    }


def compare(history: pd.DataFrame, simulated: pd.DataFrame, tz: str) -> dict:
    h, s = summarize(history, tz), summarize(simulated, tz)
    profile_rmse = {
        k: float(np.sqrt(np.mean((h["profile"][k] - s["profile"][k]) ** 2))) for k in h["profile"]
    }
    return {
        "historical": h,
        "simulated": s,
        "profile_rmse_relative": profile_rmse,
        "peak_valley_rel_err": abs(s["peak_valley_mean"] - h["peak_valley_mean"]) / h["peak_valley_mean"],
        "acf_abs_err": {lag: abs(s["acf"][lag] - h["acf"][lag]) for lag in h["acf"]},
        "mean_rel_err": abs(s["mean"] - h["mean"]) / h["mean"],
        "quantile_rel_err": {q: abs(s["quantiles"][q] - h["quantiles"][q]) / h["quantiles"][q] for q in QUANTILES},
    }


def run(sim: Simulator | None = None, years: int = 4, seed: int = 7) -> dict:
    """Simulate a multi-year window matching the history's span and compare."""
    history = load_history()
    sim = sim or Simulator.fit(history)
    tz = REGIONS[sim.region].timezone
    start = pd.Timestamp("2019-01-01", tz="UTC")
    simulated = sim.simulate(start, start + pd.DateOffset(years=years), seed=seed)
    hist = history.loc[history.index < start + pd.DateOffset(years=years)]
    return compare(hist, simulated, tz)
