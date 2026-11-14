"""Gradient-boosted trees on calendar, weather, and same-hour-last-weeks demand.

Chosen as the "stronger" model because tree ensembles handle the non-linear temperature x
hour x day-type interactions without hand-built terms. Ref: Friedman (2001) "Greedy function
approximation: a gradient boosting machine"; Ke et al. (2017) LightGBM (scikit-learn's
HistGradientBoostingRegressor is the same histogram-based approach). Boosted trees were
prominent in the GEFCom2014 load-forecasting track (Hong et al. 2016) - verify the exact
ranking claim before citing it that specifically.

Lags are >= 168 h so the model is valid for any horizon up to one week without recursion.
"""

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

from demand.features import degree_terms, local_calendar
from forecast.base import DemandForecaster

LAGS = (168, 336, 504)


class GradientBoostingForecaster(DemandForecaster):
    name = "gbm"

    def __init__(self, region: str = "PJM", level: float = 0.9, seed: int = 0, **params) -> None:
        super().__init__(region, level)
        self._model = HistGradientBoostingRegressor(
            max_iter=params.pop("max_iter", 400),
            learning_rate=params.pop("learning_rate", 0.05),
            max_leaf_nodes=params.pop("max_leaf_nodes", 31),
            min_samples_leaf=params.pop("min_samples_leaf", 40),
            l2_regularization=params.pop("l2_regularization", 1.0),
            random_state=seed,
            **params,
        )
        self._t0: pd.Timestamp | None = None

    def _features(self, data: pd.DataFrame, grid: pd.DatetimeIndex) -> pd.DataFrame:
        demand = data["demand_mw"].reindex(grid)
        temp = data["temp_c"].reindex(grid)
        cal = local_calendar(grid, self._tz)
        hdd24, cdd24 = degree_terms(temp.rolling(24, min_periods=1).mean())
        feats = pd.DataFrame(
            {
                "hour": cal["hour"],
                "dow": cal["dow"],
                "daytype": cal["daytype"],
                "doy": cal["doy"],
                "temp": temp,
                "temp_mean24": temp.rolling(24, min_periods=1).mean(),
                "temp_lag24": temp.shift(24),
                "temp_change24": temp - temp.shift(24),
                "hdd24": hdd24,
                "cdd24": cdd24,
                "years": (grid - self._t0).total_seconds() / (365.25 * 86400),
            },
            index=grid,
        )
        lags = pd.DataFrame({f"lag{lag}": demand.shift(lag) for lag in LAGS})
        feats = pd.concat([feats, lags], axis=1)
        feats["lag_mean"] = lags.mean(axis=1)
        return feats

    def fit(self, history: pd.DataFrame) -> "GradientBoostingForecaster":
        self._t0 = history.index.min()
        X = self._features(history, history.index)
        y = history["demand_mw"]
        ok = y.notna()
        self._model.fit(X.loc[ok], np.log(y[ok]))
        return self

    def predict_point(self, data: pd.DataFrame, index: pd.DatetimeIndex) -> pd.Series:
        grid = data.index.union(index)
        X = self._features(data, grid).reindex(index)
        return pd.Series(np.exp(self._model.predict(X)), index=index, name="point")
