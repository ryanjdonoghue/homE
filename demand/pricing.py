"""Hourly price signal derived from forecast demand.

The app's price curve used to be a fixed illustrative table. It is now shaped by forecast
demand: hours are ranked by forecast demand and assigned the reference table's prices in the
same rank order (quantile mapping). The price *levels* (min, max, average) therefore stay
identical to the illustrative table, but the expensive hours move to wherever demand peaks
that day. This is a stylised retail-rate analogue of the wholesale-price/load link, not a
tariff or LMP forecast.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from demand.features import local_calendar
from core.impact import RATE_USD_PER_KWH


def hourly_profile(point_mw: pd.Series, tz: str) -> list[float]:
    """24 local-hour-of-day demand values (mean if the series spans more than one day)."""
    hours = local_calendar(point_mw.index, tz)["hour"].to_numpy()
    grouped = point_mw.groupby(hours).mean().reindex(range(24))
    if grouped.isna().any():
        raise ValueError("demand series does not cover all 24 local hours")
    return grouped.tolist()


def rate_curve_from_demand(demand_by_hour: list[float], reference: list[float] = RATE_USD_PER_KWH) -> list[float]:
    """Assign sorted reference prices to hours in ascending-demand order (stable on ties)."""
    if len(demand_by_hour) != 24 or len(reference) != 24:
        raise ValueError("expected 24 hourly values")
    order = np.argsort(np.asarray(demand_by_hour), kind="stable")
    prices = np.empty(24)
    prices[order] = np.sort(np.asarray(reference))
    return prices.tolist()


# Illustrative fallback when the live fuel mix is unavailable (no API key / offline): hours with
# higher demand lean on dirtier marginal-ish plants. The 0.75-1.05 lb CO2/kWh range is an assumption
# chosen to bracket this app's own per-fuel emissions factors, NOT a measured PJM figure.
FALLBACK_CARBON_RANGE_LB_PER_KWH = (0.75, 1.05)


def fallback_carbon_curve(demand_by_hour: list[float]) -> list[float]:
    """24 lb-CO2/kWh values that rise linearly with forecast demand (illustrative)."""
    demand = np.asarray(demand_by_hour, dtype=float)
    span = demand.max() - demand.min()
    scaled = (demand - demand.min()) / span if span > 1e-9 else np.full(24, 0.5)
    low, high = FALLBACK_CARBON_RANGE_LB_PER_KWH
    return (low + (high - low) * scaled).tolist()
