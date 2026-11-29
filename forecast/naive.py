"""Naive references: the same hour yesterday (lag 24) or last week (lag 168)."""

import pandas as pd

from forecast.base import DemandForecaster


class NaiveForecaster(DemandForecaster):
    uses_weather = False

    def __init__(self, lag_hours: int, region: str = "PJM", level: float = 0.9) -> None:
        super().__init__(region, level)
        self.lag_hours = lag_hours
        self.name = f"naive_lag{lag_hours}"

    def fit(self, history: pd.DataFrame) -> "NaiveForecaster":
        return self  # nothing to learn

    def predict_point(self, data: pd.DataFrame, index: pd.DatetimeIndex) -> pd.Series:
        # Lag is relative to the target hour; data must be on a regular hourly grid.
        full = data["demand_mw"].reindex(data.index.union(index)).sort_index()
        return full.shift(self.lag_hours).reindex(index).rename("point")
