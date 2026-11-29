"""Score the fuel-cost price model against PJM's published hourly prices, and summarise what it says without them.

Prices come from a manual export of PJM Data Miner 2's hourly LMP feed (Real-Time Hourly LMPs, `rt_hrl_lmps`, or
Day-Ahead, `da_hrl_lmps`), saved as CSV files in data_private/lmp/. That folder is git-ignored: PJM's terms limit
redistribution, so the export is used here for checking only and is never committed.

The model is fitted on 2019-2023 only (like the demand models); fuel costs are EIA's monthly delivered costs. What is
scored is how well the model's hourly price tracks the published one:
  corr_level   correlation of the two over all hours
  corr_shape   correlation after removing each day's average, i.e. does it get the hours of the day right
  slope        change in published price per $1/MWh of model price (1.0 means the model has the right scale)
  bias         mean of (model - published), $/MWh
The comparison that matters for the app is the shape and the demand response, not the level: a constant added to every
hour changes nobody's savings (see docs/METHODS.md).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from demand.features import local_calendar
from demand.history import load_history
from demand.types import REGIONS
from forecast.evaluate_fuel_mix import TEST_START, load_fuel_mix
from forecast.evaluate import TRAIN_END
from forecast.price_model import FuelCostPrice

ROOT = Path(__file__).resolve().parents[1]
LMP_DIR = ROOT / "data_private" / "lmp"
COSTS_PATH = ROOT / "demand" / "history" / "pjm_fuel_costs.csv"
TIME_COLUMN = "datetime_beginning_utc"
PRICE_COLUMNS = ("total_lmp_rt", "total_lmp_da", "total_lmp")
SYSTEM_NODES = ("PJM-RTO", "PJM RTO", "PJM-RTO ZONE")


def load_fuel_costs(path: Path = COSTS_PATH) -> pd.DataFrame:
    return pd.read_csv(path, index_col=0, parse_dates=True)


def load_lmp(folder: Path = LMP_DIR) -> pd.Series | None:
    """Hourly $/MWh from every CSV in `folder` (None if there are none). If the export has several nodes, only the
    PJM system-wide one is used; hours present in two files are kept once."""
    files = sorted(folder.glob("*.csv")) if folder.exists() else []
    if not files:
        return None
    parts = []
    for path in files:
        frame = pd.read_csv(path)
        frame.columns = [c.strip().lower() for c in frame.columns]
        price_col = next((c for c in PRICE_COLUMNS if c in frame.columns), None)
        if TIME_COLUMN not in frame.columns or price_col is None:
            raise ValueError(f"{path.name}: need columns {TIME_COLUMN!r} and one of {PRICE_COLUMNS}, got {list(frame.columns)}")
        if "pnode_name" in frame.columns:
            wanted = frame["pnode_name"].astype(str).str.upper().isin([n.upper() for n in SYSTEM_NODES])
            if wanted.any():
                frame = frame[wanted]
            elif frame["pnode_name"].nunique() > 1:
                raise ValueError(f"{path.name}: several nodes and none is the PJM system node {SYSTEM_NODES}")
        stamps = pd.to_datetime(frame[TIME_COLUMN], utc=True, format="mixed")  # month-first dates as the export writes them
        parts.append(pd.Series(pd.to_numeric(frame[price_col], errors="coerce").to_numpy(), index=stamps))
    series = pd.concat(parts)
    return series[~series.index.duplicated(keep="last")].sort_index().rename("published_usd_per_mwh")


def model_price(history: pd.DataFrame | None = None, mix: pd.DataFrame | None = None, costs: pd.DataFrame | None = None):
    """(fitted model, model price for every history hour with demand), using observed demand."""
    history = load_history() if history is None else history
    mix = load_fuel_mix().reindex(history.index) if mix is None else mix.reindex(history.index)
    costs = load_fuel_costs() if costs is None else costs
    demand = history["demand_mw"]
    train = demand.index < TRAIN_END
    model = FuelCostPrice().fit(demand[train], mix[train])
    return model, model.price_usd_per_mwh(demand.dropna(), costs)


def summarise(price: pd.Series, model: FuelCostPrice | None = None, demand: pd.Series | None = None) -> pd.Series:
    """What the model says on the test period, without any published prices."""
    tz = REGIONS["PJM"].timezone
    test = price[price.index >= TEST_START].dropna()
    local = test.index.tz_convert(tz)
    rows = {"mean_usd_per_mwh": test.mean(), "p10": test.quantile(0.1), "p50": test.median(), "p90": test.quantile(0.9), "p99": test.quantile(0.99)}
    by_hour = test.groupby(local.hour).mean()
    rows["mean_by_local_hour_max_minus_min"] = float(by_hour.max() - by_hour.min())
    by_month = test.groupby(local.month).mean()
    rows["mean_january"], rows["mean_may"] = float(by_month[1]), float(by_month[5])
    if model is not None and demand is not None:  # mean price in the lowest and the highest demand band of the fit
        band = model._band(demand.reindex(test.index))
        by_band = test.groupby(band).mean()
        rows["mean_lowest_demand_band"], rows["mean_highest_demand_band"] = float(by_band.iloc[0]), float(by_band.iloc[-1])
    day = pd.Series(local.date, index=test.index)
    rows["mean_within_day_range"] = float((test.groupby(day).max() - test.groupby(day).min()).mean())
    return pd.Series(rows, name="value").round(4)


def compare(price: pd.Series, published: pd.Series) -> pd.Series:
    """Scores of the model against published prices over the hours both have, on the test period."""
    both = pd.concat([price.rename("model"), published.rename("published")], axis=1).dropna()
    both = both[both.index >= TEST_START]
    if len(both) < 48:
        raise ValueError(f"only {len(both)} overlapping hours in the test period; export more months")
    tz = REGIONS["PJM"].timezone
    day = pd.Series(both.index.tz_convert(tz).date, index=both.index)
    shape = both - both.groupby(day).transform("mean")
    complete = day.map(day.value_counts()) == 24  # shape needs whole days
    slope = float(np.polyfit(both["model"], both["published"], 1)[0])
    return pd.Series(
        {
            "n_hours": len(both),
            "corr_level": float(both["model"].corr(both["published"])),
            "corr_shape": float(shape.loc[complete, "model"].corr(shape.loc[complete, "published"])),
            "slope_published_per_model": slope,
            "bias_usd_per_mwh": float((both["model"] - both["published"]).mean()),
            "mean_published": float(both["published"].mean()),
            "mean_model": float(both["model"].mean()),
        }
    )
