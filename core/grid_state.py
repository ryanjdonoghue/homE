"""One snapshot of 'what the grid is doing': observed demand, forecast + band, stress, price curve.

Pure (no Streamlit) so it can be tested; ui_common wraps it in a cache.
"""

from __future__ import annotations

from collections.abc import Callable

from dataclasses import dataclass

import numpy as np
import pandas as pd

from demand.pricing import hourly_profile
from demand.providers import DemandProvider
from demand.history import load_history
from demand.stress import seasonal_thresholds, stress_fraction, stress_level
from demand.types import REGIONS
from forecast.base import HISTORY_LOOKBACK_HOURS, DemandForecaster, Forecast

HORIZON_HOURS = 48
LOOKBACK_CHART_HOURS = 24


@dataclass
class GridState:
    region: str
    now: pd.Timestamp  # UTC, floored to the hour
    source: str  # live | cached
    note: str
    observed: pd.Series  # recent observed demand (MW), UTC index, up to `now`
    forecast: Forecast  # next HORIZON_HOURS from `now`
    day_forecast: Forecast  # the current local day (0:00-24:00), used for the price curve
    thresholds: tuple[float, float]  # (elevated MW, strained MW)
    current_mw: float
    level: str
    fraction: float
    demand_by_hour: list[float]  # 24 values, local hour of day
    rates: list[float] | None  # 24 $/kWh values priced from forecast demand (None when no price model was given)
    local_hour: int
    peak_hours: list[int]


def build_grid_state(
    provider: DemandProvider,
    forecaster: DemandForecaster,
    region: str = "PJM",
    now: pd.Timestamp | None = None,
    rate_fn: Callable[[pd.Series, str], list[float]] | None = None,  # forecast demand (MW), tz -> 24 local-hour $/kWh
) -> GridState:
    tz = REGIONS[region].timezone
    now = (now or pd.Timestamp.now(tz="UTC")).floor("h")
    end = now + pd.Timedelta(hours=HORIZON_HOURS)
    series = provider.get_series(region, now - pd.Timedelta(hours=HISTORY_LOOKBACK_HOURS), end)
    data = series.data.copy()
    data.loc[data.index >= now, "demand_mw"] = np.nan  # the future is never an input

    forecast = forecaster.predict_frame(data, pd.date_range(now, end, freq="h", inclusive="left"), series.source)
    local_midnight = now.tz_convert(tz).normalize()
    next_midnight = (local_midnight + pd.Timedelta(hours=36)).normalize()  # clock-change days are 23 or 25 hours long
    day_index = pd.date_range(local_midnight.tz_convert("UTC"), next_midnight.tz_convert("UTC"), freq="h", inclusive="left")
    day_forecast = forecaster.predict_frame(data, day_index, series.source)

    observed = data["demand_mw"].dropna()
    history = load_history()["demand_mw"]
    thresholds = seasonal_thresholds(history, now.tz_convert(tz).month)
    # Compare like with like: forecast demand for the current hour if no observation is available yet.
    current = float(observed.iloc[-1]) if len(observed) else float(forecast.point.iloc[0])
    floor_mw = float(history.quantile(0.05))
    by_hour = hourly_profile(day_forecast.point, tz)
    return GridState(
        region=region,
        now=now,
        source=series.source,
        note=series.note,
        observed=observed,
        forecast=forecast,
        day_forecast=day_forecast,
        thresholds=thresholds,
        current_mw=current,
        level=stress_level(current, thresholds),
        fraction=stress_fraction(current, thresholds, floor_mw),
        demand_by_hour=by_hour,
        rates=rate_fn(day_forecast.point, tz) if rate_fn else None,
        local_hour=int(now.tz_convert(tz).hour),
        peak_hours=sorted(int(h) for h in np.argsort(by_hour)[-4:]),
    )
