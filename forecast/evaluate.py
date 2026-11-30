"""Time-based evaluation of every forecaster against naive baselines and PJM's day-ahead forecast.

Split (no shuffling; each slice is strictly later than the previous):
  train        2019-01-01 .. 2023-12-31   fit the model (on observed ERA5 temperature)
  calibration  2024-02-01 .. 2025-10-31   learn the uncertainty band
  test         2025-11-01 .. 2026-10-31   report metrics: one full, most recent year (all four seasons)
Calibration starts in February 2024 because Open-Meteo's archived day-ahead temperature forecast is only
dependable from then (see docs/METHODS.md, "Forecast archive audit"); the test window is fully covered.

Each weather-using model is scored twice:
  observed   it is handed the temperature that actually happened (ERA5). Optimistic: nobody has that in advance.
  forecast   it is handed the temperature forecast 24 h ahead (Open-Meteo archive). This is what the live app has,
             and the like-for-like comparison with PJM, whose own day-ahead demand forecast also used a weather forecast.
The uncertainty band is calibrated under the same weather condition it is scored with.
Metrics use only hours where every compared model and the actual are available, so the comparison is like-for-like.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from demand.history import load_history
from forecast.base import DemandForecaster
from forecast.baseline import RegressionForecaster
from forecast.gbm import GradientBoostingForecaster
from forecast.naive import NaiveForecaster

TRAIN_END = pd.Timestamp("2024-01-01", tz="UTC")
CAL_START = pd.Timestamp("2024-02-01", tz="UTC")
CAL_END = pd.Timestamp("2025-01-01", tz="UTC")  # default end of calibration; also where the fuel-mix evaluation tests from
TEST_START = pd.Timestamp("2025-11-01", tz="UTC")  # the forecaster comparison tests on this full year
TEST_END = pd.Timestamp("2026-11-01", tz="UTC")


@dataclass
class Splits:
    train: pd.DataFrame
    calibration: pd.DataFrame
    test: pd.DataFrame


def split_history(history: pd.DataFrame, test_start: pd.Timestamp = CAL_END, test_end: pd.Timestamp | None = None) -> Splits:
    """Train before TRAIN_END, calibrate from CAL_START to `test_start`, test from `test_start` (to `test_end` if given)."""
    test = history.index >= test_start
    if test_end is not None:
        test &= history.index < test_end
    return Splits(
        history.loc[history.index < TRAIN_END],
        history.loc[(history.index >= CAL_START) & (history.index < test_start)],
        history.loc[test],
    )


def build_models() -> list[DemandForecaster]:
    return [NaiveForecaster(24), NaiveForecaster(168), RegressionForecaster(), GradientBoostingForecaster()]


def mape(actual: pd.Series, pred: pd.Series) -> float:
    return float((100 * (pred - actual).abs() / actual).mean())


def rmse(actual: pd.Series, pred: pd.Series) -> float:
    return float(np.sqrt(((pred - actual) ** 2).mean()))


def with_weather(frame: pd.DataFrame, weather: str) -> pd.DataFrame:
    """The frame with its `temp_c` column swapped for the day-ahead forecast when weather == "forecast"."""
    if weather == "observed":
        return frame
    return frame.assign(temp_c=frame["temp_fc_c"])


def _band_stats(actual: pd.Series, frame: pd.DataFrame, row: dict) -> None:
    if "lower" in frame:
        inside = (actual >= frame["lower"]) & (actual <= frame["upper"])
        row["coverage_90"] = float(inside.mean())
        row["mean_band_width_%"] = float(100 * ((frame["upper"] - frame["lower"]) / frame["point"]).mean())


def evaluate(history: pd.DataFrame | None = None, models: list[DemandForecaster] | None = None) -> pd.DataFrame:
    """One row per (model, weather): MAPE %, RMSE MW, peak-hour MAPE, interval coverage and width."""
    history = load_history() if history is None else history
    splits = split_history(history, TEST_START, TEST_END)
    models = models or build_models()
    # Context so lags are available at the very start of each scored slice.
    test_context = pd.concat([splits.calibration.iloc[-24 * 21 :], splits.test])
    cal_context = pd.concat([splits.train.iloc[-24 * 21 :], splits.calibration])

    preds: dict[tuple[str, str], pd.DataFrame] = {}
    for model in models:
        model.fit(splits.train)  # always on observed temperature
        for weather in ("observed", "forecast") if model.uses_weather else ("none",):
            w = "observed" if weather == "none" else weather
            cal_index = splits.calibration.index
            if w == "forecast":  # score only hours that have a forecast temperature
                cal_index = cal_index[splits.calibration["temp_fc_c"].notna().to_numpy()]
            model.calibrate(with_weather(cal_context, w), cal_index)
            preds[(model.name, weather)] = model.predict_frame(with_weather(test_context, w), splits.test.index).to_frame()
    preds[("pjm_day_ahead", "own forecast")] = pd.DataFrame({"point": splits.test["df_mw"]})

    actual = splits.test["demand_mw"]
    ok = actual.notna() & splits.test["temp_fc_c"].notna()
    for frame in preds.values():
        ok &= frame["point"].notna()
    actual = actual[ok]
    peak = actual >= actual.quantile(0.95)

    rows = []
    for (name, weather), frame in preds.items():
        frame = frame.loc[ok]
        row = {
            "model": name,
            "weather": weather,
            "MAPE_%": mape(actual, frame["point"]),
            "RMSE_MW": rmse(actual, frame["point"]),
            "peak_hours_MAPE_%": mape(actual[peak], frame["point"][peak]),
            "n_hours": int(ok.sum()),
        }
        _band_stats(actual, frame, row)
        rows.append(row)
    return pd.DataFrame(rows).set_index(["model", "weather"])


def yearly_bias(history: pd.DataFrame | None = None) -> pd.Series:
    """Mean log error (%) of the GBM with forecast weather, per calendar year from the calibration slice on.
    Positive means actual demand ran above the prediction: the drift that makes the band under-cover."""
    history = load_history() if history is None else history
    splits = split_history(history)
    model = GradientBoostingForecaster().fit(splits.train)
    later = history.loc[history.index >= CAL_START]
    data = with_weather(pd.concat([splits.train.iloc[-24 * 21 :], later]), "forecast")
    index = later.index[later["temp_fc_c"].notna().to_numpy()]
    pred = model.predict_point(data, index)
    err = np.log(later["demand_mw"].reindex(index) / pred).dropna()
    return (100 * err.groupby(err.index.year).mean()).rename("mean_log_error_%")
