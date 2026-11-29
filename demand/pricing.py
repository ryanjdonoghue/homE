"""Hourly retail price derived from forecast demand.

Forecast demand -> which fuels supply the next MW (forecast/price_model.py) -> their fuel cost ($/MWh) ->
retail rate = a fixed adder + that energy cost, with its hourly swing magnified (SPREAD_FACTOR). The adder stands in for everything the energy cost leaves out
(delivery, taxes, margin); it is the same in every hour, so it does not change which hours are cheaper.
"""

from __future__ import annotations

import pandas as pd

from demand.features import local_calendar


def hourly_profile(point_mw: pd.Series, tz: str) -> list[float]:
    """24 local-hour-of-day demand values (mean if the series spans more than one day)."""
    hours = local_calendar(point_mw.index, tz)["hour"].to_numpy()
    grouped = point_mw.groupby(hours).mean().reindex(range(24))
    if grouped.isna().any():
        raise ValueError("demand series does not cover all 24 local hours")
    return grouped.tolist()


RETAIL_ADDER_USD_PER_KWH = 0.10  # assumption: flat non-energy part of a residential rate (see docs/ASSUMPTIONS.md)
# Assumption: the fuel-cost model omits scarcity and congestion pricing, so it understates how far real prices swing
# between quiet and busy hours. Its hourly deviation from the day's average is multiplied by this factor.
SPREAD_FACTOR = 5.0


def retail_rates(wholesale_usd_per_mwh: pd.Series, tz: str) -> list[float]:
    """24 local-hour $/kWh values from an hourly wholesale energy cost ($/MWh) for one day: the day's average cost
    plus SPREAD_FACTOR times each hour's deviation from it, plus the flat adder."""
    by_hour = hourly_profile(wholesale_usd_per_mwh, tz)
    mean = sum(by_hour) / 24
    return [RETAIL_ADDER_USD_PER_KWH + (mean + SPREAD_FACTOR * (w - mean)) / 1000 for w in by_hour]
