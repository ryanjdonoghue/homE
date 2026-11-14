"""Time-based evaluation of every forecaster against naive baselines and PJM's day-ahead forecast.

Split (no shuffling; each slice is strictly later than the previous):
  train        2019-01-01 .. 2023-12-31   fit the model
  calibration  2024-01-01 .. 2024-12-31   learn the uncertainty band
  test         2025-01-01 .. end of data  report metrics
Metrics are computed on hours where every compared model (and the actual) is available, so the
comparison is like-for-like. Weather is observed (ERA5), not forecast: see METHODS limitations.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from demand.simulator import load_history
from forecast.base import DemandForecaster
from forecast.baseline import RegressionForecaster
from forecast.gbm import GradientBoostingForecaster
from forecast.naive import NaiveForecaster

TRAIN_END = pd.Timestamp("2024-01-01", tz="UTC")
CAL_END = pd.Timestamp("2025-01-01", tz="UTC")


@dataclass
class Splits:
    train: pd.DataFrame
    calibration: pd.DataFrame
    test: pd.DataFrame


def split_history(history: pd.DataFrame) -> Splits:
    return Splits(
        history.loc[history.index < TRAIN_END],
        history.loc[(history.index >= TRAIN_END) & (history.index < CAL_END)],
        history.loc[history.index >= CAL_END],
    )


def build_models() -> list[DemandForecaster]:
    return [NaiveForecaster(24), NaiveForecaster(168), RegressionForecaster(), GradientBoostingForecaster()]


def mape(actual: pd.Series, pred: pd.Series) -> float:
    return float((100 * (pred - actual).abs() / actual).mean())


def rmse(actual: pd.Series, pred: pd.Series) -> float:
    return float(np.sqrt(((pred - actual) ** 2).mean()))


def evaluate(history: pd.DataFrame | None = None, models: list[DemandForecaster] | None = None) -> pd.DataFrame:
    """One row per model: MAPE %, RMSE MW, peak-hour MAPE, interval coverage and width."""
    history = load_history() if history is None else history
    splits = split_history(history)
    models = models or build_models()
    # Context so lags are available at the very start of the test period.
    context = pd.concat([splits.calibration.iloc[-24 * 21 :], splits.test])
    cal_context = pd.concat([splits.train.iloc[-24 * 21 :], splits.calibration])

    preds: dict[str, pd.DataFrame] = {}
    for model in models:
        model.fit(splits.train)
        model.calibrate(cal_context, splits.calibration.index)  # score the calibration slice only
        preds[model.name] = model.predict_frame(context, splits.test.index).to_frame()
    preds["pjm_day_ahead"] = pd.DataFrame({"point": splits.test["df_mw"]})

    actual = splits.test["demand_mw"]
    ok = actual.notna()
    for frame in preds.values():
        ok &= frame["point"].notna()
    actual = actual[ok]
    peak = actual >= actual.quantile(0.95)

    rows = []
    for name, frame in preds.items():
        frame = frame.loc[ok]
        row = {
            "model": name,
            "MAPE_%": mape(actual, frame["point"]),
            "RMSE_MW": rmse(actual, frame["point"]),
            "peak_hours_MAPE_%": mape(actual[peak], frame["point"][peak]),
            "n_hours": int(ok.sum()),
        }
        if "lower" in frame:
            inside = (actual >= frame["lower"]) & (actual <= frame["upper"])
            row["coverage_90"] = float(inside.mean())
            row["mean_band_width_%"] = float(100 * ((frame["upper"] - frame["lower"]) / frame["point"]).mean())
        rows.append(row)
    return pd.DataFrame(rows).set_index("model")
