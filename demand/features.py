"""Calendar and temperature features shared by the simulator and the forecasters.

The regression design follows the standard short-term load forecasting recipe: a
hour-of-day x day-type profile, a smooth seasonal term, and piecewise-linear
temperature response (heating / cooling degrees above/below a balance point). See
docs/METHODS.md for references.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from pandas.tseries.holiday import USFederalHolidayCalendar

BALANCE_C = 18.0  # ~65 F, the conventional heating/cooling degree-day base
TIME_BLOCKS = ((0, 6), (6, 12), (12, 18), (18, 24))  # local hours; temp response differs by block
_HOLIDAYS = USFederalHolidayCalendar()


def local_calendar(index: pd.DatetimeIndex, tz: str) -> pd.DataFrame:
    """Local hour, day type (0 weekday, 1 Saturday, 2 Sunday/federal holiday), day of year."""
    local = index.tz_convert(tz)
    dates = local.normalize().tz_localize(None)
    holidays = _HOLIDAYS.holidays(dates.min(), dates.max())
    daytype = np.where(local.day_of_week == 5, 1, np.where(local.day_of_week == 6, 2, 0))
    daytype = np.where(dates.isin(holidays), 2, daytype)
    return pd.DataFrame(
        {"hour": local.hour, "daytype": daytype, "doy": local.day_of_year, "dow": local.day_of_week},
        index=index,
    )


def degree_terms(temp_c: pd.Series) -> tuple[pd.Series, pd.Series]:
    return (BALANCE_C - temp_c).clip(lower=0), (temp_c - BALANCE_C).clip(lower=0)


def design_matrix(index: pd.DatetimeIndex, temp_c: pd.Series, tz: str, t0: pd.Timestamp | None = None) -> pd.DataFrame:
    """Regression design for ``log(demand)``. ``temp_c`` must be aligned to ``index``."""
    cal = local_calendar(index, tz)
    temp = temp_c.reindex(index)
    hdd, cdd = degree_terms(temp)
    # Thermal inertia: buildings respond to the last day's weather, not only this hour's.
    temp24 = temp.rolling(24, min_periods=1).mean()
    hdd24, cdd24 = degree_terms(temp24)

    cols: dict[str, np.ndarray] = {}
    slot = cal["daytype"] * 24 + cal["hour"]
    for s in range(72):
        cols[f"profile_{s}"] = (slot == s).to_numpy(float)
    angle = 2 * np.pi * cal["doy"] / 365.25
    for k in (1, 2):
        cols[f"season_cos{k}"] = np.cos(k * angle).to_numpy()
        cols[f"season_sin{k}"] = np.sin(k * angle).to_numpy()
    t0 = t0 if t0 is not None else pd.Timestamp("2019-01-01", tz="UTC")
    cols["trend_years"] = ((index - t0).total_seconds() / (365.25 * 86400)).to_numpy()
    for lo, hi in TIME_BLOCKS:
        mask = ((cal["hour"] >= lo) & (cal["hour"] < hi)).to_numpy(float)
        cols[f"hdd_{lo}"] = hdd.to_numpy() * mask
        cols[f"cdd_{lo}"] = cdd.to_numpy() * mask
    cols["hdd_sq"] = hdd.to_numpy() ** 2
    cols["cdd_sq"] = cdd.to_numpy() ** 2
    cols["hdd24"] = hdd24.to_numpy()
    cols["cdd24"] = cdd24.to_numpy()
    return pd.DataFrame(cols, index=index)


def fit_log_ols(X: pd.DataFrame, demand_mw: pd.Series, ridge: float = 1e-3) -> np.ndarray:
    """Ridge-stabilised least squares of log(demand) on the design matrix."""
    mask = demand_mw.notna() & X.notna().all(axis=1)
    A = X.loc[mask].to_numpy()
    y = np.log(demand_mw.loc[mask].to_numpy())
    return np.linalg.solve(A.T @ A + ridge * np.eye(A.shape[1]), A.T @ y)
