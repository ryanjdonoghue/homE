"""Forecaster interface, forecast container, and the shared uncertainty band.

Uncertainty: split-conformal-style empirical quantiles of the log forecast error, computed
per local hour of day on a calibration slice that comes strictly after the training data
and before the test data. This is the simplest distribution-free interval; it assumes the
future error distribution resembles the calibration period (see docs/METHODS.md).
Refs: Vovk et al., "Algorithmic Learning in a Random World" (2005) for conformal prediction;
Hong & Fan (2016) for why interval/probabilistic output matters in load forecasting.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

import numpy as np
import pandas as pd

from demand.features import local_calendar
from demand.types import REGIONS, DemandProvider

MAX_HORIZON_HOURS = 168
HISTORY_LOOKBACK_HOURS = 24 * 21  # 3 weeks: enough for the 504 h lag used by the GBM


@dataclass
class Forecast:
    """Hourly forecast on a UTC index. ``lower``/``upper`` bound a ``level`` central interval."""

    index: pd.DatetimeIndex
    point: pd.Series
    lower: pd.Series
    upper: pd.Series
    model: str
    level: float
    source: str  # source of the input data ("live" | "cached")

    def to_frame(self) -> pd.DataFrame:
        return pd.DataFrame({"point": self.point, "lower": self.lower, "upper": self.upper})


class DemandForecaster(ABC):
    """``predict(region, start, horizon_hours)`` -> point estimate + uncertainty band."""

    name: str = "forecaster"
    uses_weather: bool = True  # False for models that look only at past demand

    def __init__(self, region: str = "PJM", level: float = 0.9) -> None:
        self.region = region
        self.level = level
        self._tz = REGIONS[region].timezone
        self._resid_q: pd.DataFrame | None = None  # index local hour, columns lo/hi (log ratio)

    # ---- to implement --------------------------------------------------------------
    @abstractmethod
    def fit(self, history: pd.DataFrame) -> "DemandForecaster":
        """Fit on hourly ``demand_mw`` / ``temp_c`` (UTC index)."""

    @abstractmethod
    def predict_point(self, data: pd.DataFrame, index: pd.DatetimeIndex) -> pd.Series:
        """Point forecast (MW) for ``index``. ``data`` holds temperature over the whole window
        and observed demand up to the forecast origin (and possibly beyond; models must not use it)."""

    # ---- shared --------------------------------------------------------------------
    def calibrate(self, data: pd.DataFrame, index: pd.DatetimeIndex | None = None) -> "DemandForecaster":
        """Learn the error band from a held-out slice that follows the training data.

        ``data`` may include leading context rows (for lags); errors are scored only on ``index``.
        """
        index = data.index if index is None else index
        pred = self.predict_point(data, index)
        actual = data["demand_mw"].reindex(index)
        ok = actual.notna() & pred.notna()
        log_err = np.log(actual[ok] / pred[ok])
        hours = local_calendar(log_err.index, self._tz)["hour"]
        tail = (1 - self.level) / 2
        grouped = log_err.groupby(hours.to_numpy())
        self._resid_q = pd.DataFrame({"lo": grouped.quantile(tail), "hi": grouped.quantile(1 - tail)})
        return self

    def band(self, point: pd.Series) -> tuple[pd.Series, pd.Series]:
        if self._resid_q is None:
            raise RuntimeError("call calibrate() before requesting an uncertainty band")
        hours = local_calendar(point.index, self._tz)["hour"].to_numpy()
        lo = self._resid_q["lo"].reindex(hours).to_numpy()
        hi = self._resid_q["hi"].reindex(hours).to_numpy()
        return point * np.exp(lo), point * np.exp(hi)

    def predict_frame(self, data: pd.DataFrame, index: pd.DatetimeIndex, source: str = "") -> Forecast:
        point = self.predict_point(data, index)
        lower, upper = self.band(point)
        return Forecast(index, point, lower, upper, self.name, self.level, source)

    def predict(
        self, region: str, start: pd.Timestamp, horizon_hours: int, provider: DemandProvider | None = None
    ) -> Forecast:
        """Forecast [start, start + horizon). Pulls recent demand + weather from the provider."""
        if region != self.region:
            raise ValueError(f"forecaster was fitted for {self.region}, not {region}")
        if not 1 <= horizon_hours <= MAX_HORIZON_HOURS:
            raise ValueError(f"horizon_hours must be in [1, {MAX_HORIZON_HOURS}]")
        if provider is None:
            from demand.providers import get_provider

            provider = get_provider()
        start = start.floor("h")
        end = start + pd.Timedelta(hours=horizon_hours)
        series = provider.get_series(region, start - pd.Timedelta(hours=HISTORY_LOOKBACK_HOURS), end)
        data = series.data.copy()
        data.loc[data.index >= start, "demand_mw"] = np.nan  # the future is not observed
        index = pd.date_range(start, end, freq="h", inclusive="left")
        return self.predict_frame(data, index, series.source)
