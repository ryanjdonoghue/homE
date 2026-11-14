"""Transparent baseline: log-linear regression on calendar + heating/cooling degrees.

log(demand) = hour x day-type profile + seasonal harmonics + trend
              + HDD/CDD (by time of day, quadratic, and 24 h-smoothed)
This is the classic "regression with weather" short-term load forecasting model; the
coefficients are inspectable via ``coefficients()``. Refs: Hong & Fan (2016) review;
Hong, Pinson & Fan (2014) GEFCom2012 "benchmark" regression; Hippert, Pedreira & Souza (2001)
for the neural-network alternative this baseline is compared against in spirit.
"""

import numpy as np
import pandas as pd

from demand.features import design_matrix, fit_log_ols
from forecast.base import DemandForecaster


class RegressionForecaster(DemandForecaster):
    name = "regression"

    def __init__(self, region: str = "PJM", level: float = 0.9) -> None:
        super().__init__(region, level)
        self._beta: np.ndarray | None = None
        self._columns: list[str] = []
        self._t0: pd.Timestamp | None = None

    def fit(self, history: pd.DataFrame) -> "RegressionForecaster":
        self._t0 = history.index.min()
        X = design_matrix(history.index, history["temp_c"], self._tz, self._t0)
        self._columns = list(X.columns)
        self._beta = fit_log_ols(X, history["demand_mw"])
        return self

    def predict_point(self, data: pd.DataFrame, index: pd.DatetimeIndex) -> pd.Series:
        assert self._beta is not None and self._t0 is not None, "fit() first"
        grid = data.index.union(index)
        X = design_matrix(grid, data["temp_c"].reindex(grid), self._tz, self._t0)
        return pd.Series(np.exp(X.to_numpy() @ self._beta), index=grid).reindex(index).rename("point")

    def coefficients(self) -> pd.Series:
        assert self._beta is not None, "fit() first"
        return pd.Series(self._beta, index=self._columns)
