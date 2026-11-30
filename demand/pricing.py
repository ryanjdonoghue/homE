"""Hourly retail price derived from forecast demand.

Forecast demand -> which fuels supply the next MW (forecast/price_model.py) -> their fuel cost ($/MWh) -> the day's
hourly price shape and how big its swing is against a typical day -> scaled to a published retail time-of-use gap.
The fuel-cost model leaves out capacity, transmission and scarcity costs, which are most of a real peak/off-peak gap,
so its own swing is far smaller than a retail tariff's; the calibration below closes that gap with a cited number.
"""

from __future__ import annotations

import pandas as pd

from demand.features import local_calendar


def hourly_profile(point_mw: pd.Series, tz: str) -> list[float]:
    """24 local-hour-of-day values (mean if the series spans more than one day; on a clock-change day the repeated
    hour is averaged and the one skipped hour is interpolated from its neighbours)."""
    hours = local_calendar(point_mw.index, tz)["hour"].to_numpy()
    grouped = point_mw.groupby(hours).mean().reindex(range(24)).interpolate(limit=1, limit_direction="both")
    if grouped.isna().any():
        raise ValueError("demand series does not cover all 24 local hours")
    return grouped.tolist()


# Calibration to a regulated Maryland retail time-of-use tariff in PJM territory: BGE Standard Offer Service, Schedule RL
# (supply + transmission, September 2025): off-peak 12.750 cents/kWh, on-peak 22.388 cents/kWh. See docs/ASSUMPTIONS.md.
OFFPEAK_USD_PER_KWH = 0.12750
PEAK_GAP_USD_PER_KWH = 0.22388 - OFFPEAK_USD_PER_KWH
# A day's gap is the tariff's gap times how big that day's modelled price swing is relative to a typical day, within bounds
# (PJM's market monitor reports on-/off-peak price ratios from about 1.3 in winter to about 2 in summer).
MIN_SEVERITY, MAX_SEVERITY = 0.25, 2.0


def retail_rates(wholesale_usd_per_mwh: pd.Series, tz: str, reference_gap_usd_per_mwh: float) -> list[float]:
    """24 local-hour $/kWh values for one day. The fuel-cost model says which hours are dearer (its shape) and how
    big the day's swing is compared with a typical day (`reference_gap`, the median daily max-min of the model's
    price over history). The level and size of the gap come from the tariff above: a typical day spans exactly the
    tariff's off-peak to on-peak gap; calmer or busier days scale it between MIN_SEVERITY and MAX_SEVERITY."""
    by_hour = hourly_profile(wholesale_usd_per_mwh, tz)
    low, gap = min(by_hour), max(by_hour) - min(by_hour)
    if gap <= 1e-9:
        return [OFFPEAK_USD_PER_KWH] * 24
    severity = min(max(gap / reference_gap_usd_per_mwh, MIN_SEVERITY), MAX_SEVERITY)
    return [OFFPEAK_USD_PER_KWH + PEAK_GAP_USD_PER_KWH * severity * (w - low) / gap for w in by_hour]
