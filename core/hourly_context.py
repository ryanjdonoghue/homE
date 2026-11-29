"""One day of grid context, shared by every page: demand, price and carbon for each local hour.

The Plan page, the Money view and the electron page all read the same HourlyContext, so a schedule costs the
same on every page. The price curve is the reference rate table ranked by forecast demand (demand/pricing.py);
the carbon curve is the average intensity of PJM's latest fuel mix by local hour (core/impact.py). Every fallback is
decided here, once, and named in `rate_source` / `carbon_source` so a page can say what it is showing.

Pure (no Streamlit): ui_common wraps the builder in a cache.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from core.grid_state import GridState
from core.impact import RATE_USD_PER_KWH, hourly_carbon_intensity, uncounted_share
from demand.pricing import fallback_carbon_curve
from demand.types import REGIONS
from forecast.fuel_mix import DemandResponse, intensity_from_mix

RATES_FROM_DEMAND = "Reference rate table, ordered by forecast demand"
RATES_STATIC = "Reference rate table (demand forecast unavailable)"
CARBON_MODELLED = "Yesterday's PJM mix adjusted to today's forecast demand"
CARBON_FROM_MIX = "Average intensity of the last 24 hours of PJM's fuel mix"
CARBON_FALLBACK = "Illustrative curve that rises with demand (fuel mix unavailable)"


@dataclass(frozen=True)
class HourlyContext:
    """24 values each, indexed by local hour of day (0-23)."""

    rates: tuple[float, ...]  # $/kWh
    carbon_lb_per_kwh: tuple[float, ...]
    demand_mw: tuple[float, ...] | None  # forecast demand; None when the forecast is unavailable
    peak_hours: tuple[int, ...]  # the highest-demand hours (empty when demand is unavailable)
    rate_source: str
    carbon_source: str
    uncounted_share: float = 0.0  # average share of generation with no published CO2 factor (left out of carbon)

    def __post_init__(self):
        if len(self.rates) != 24 or len(self.carbon_lb_per_kwh) != 24:
            raise ValueError("an hourly context needs 24 rates and 24 carbon values")

    @property
    def avg_rate(self) -> float:
        return sum(self.rates) / 24

    @property
    def avg_intensity(self) -> float:
        return sum(self.carbon_lb_per_kwh) / 24

    @property
    def uses_fallback(self) -> bool:
        return self.rate_source == RATES_STATIC or self.carbon_source == CARBON_FALLBACK


def modelled_carbon_curve(
    state: GridState, recent_mix: pd.DataFrame, response: DemandResponse
) -> tuple[list[float], int] | None:
    """(today's 24 local-hour carbon curve in lb CO2/kWh, number of its hours that are observed).

    Hours EIA has already published use the observed PJM intensity. The rest are yesterday's observed mix moved by the
    demand response to today's forecast demand (forecast/fuel_mix.py). PJM's fuel mix is published about a day behind
    the clock (demand is 1 to 2 hours behind), so often no hour of today is observed yet.

    `recent_mix` is PJM generation by fuel (MW, UTC index). Returns None when too much of it is missing to build a
    full day (a couple of missing hours are interpolated)."""
    tz = REGIONS[state.region].timezone
    day = state.day_forecast.point  # forecast demand for each hour of today's local day, UTC index
    observed_demand = state.observed
    predicted = response.predict_intensity(day, observed_demand, recent_mix.reindex(recent_mix.index.union(day.index)))
    seen = intensity_from_mix(recent_mix.reindex(day.index))  # NaN for hours EIA has not published yet
    curve = seen.where(seen.notna(), predicted).interpolate(limit=2, limit_direction="both")
    if curve.isna().any() or len(curve) != 24:
        return None
    by_hour = pd.Series(curve.to_numpy(), index=curve.index.tz_convert(tz).hour).sort_index()
    return (by_hour.tolist(), int(seen.notna().sum())) if len(by_hour) == 24 else None


def build_hourly_context(
    state: GridState | None,
    hourly_mix: dict | None,
    recent_mix: pd.DataFrame | None = None,
    response: DemandResponse | None = None,
) -> HourlyContext:
    """`state`: the grid snapshot (None if demand could not be forecast). `hourly_mix`: the last 24 hours' fuel mix
    keyed by local hour (None if unavailable). `recent_mix` + `response`: when both are given, the carbon curve is
    the modelled one above. Raises RuntimeError when nothing can supply a carbon curve."""
    left_out = 0.0
    modelled = (
        modelled_carbon_curve(state, recent_mix, response)
        if state is not None and recent_mix is not None and response is not None
        else None
    )
    if modelled is not None:
        carbon, n_observed = modelled
        carbon_source = CARBON_MODELLED if n_observed == 0 else f"Observed PJM mix for {n_observed} h already published, then {CARBON_MODELLED[0].lower() + CARBON_MODELLED[1:]}"
    elif hourly_mix is not None:
        carbon, carbon_source = hourly_carbon_intensity(hourly_mix), CARBON_FROM_MIX
    elif state is not None:
        carbon, carbon_source = fallback_carbon_curve(state.demand_by_hour), CARBON_FALLBACK
    else:
        raise RuntimeError("No grid data is available: neither the fuel mix nor the demand forecast could be loaded.")
    if hourly_mix is not None:
        left_out = sum(uncounted_share(hourly_mix.get(hour, {})) for hour in range(24)) / 24
    elif recent_mix is not None and modelled is not None:
        left_out = sum(uncounted_share(row.dropna().to_dict()) for _, row in recent_mix.tail(24).iterrows()) / 24
    if state is None:
        return HourlyContext(tuple(RATE_USD_PER_KWH), tuple(carbon), None, (), RATES_STATIC, carbon_source, left_out)
    return HourlyContext(
        tuple(state.rates), tuple(carbon), tuple(state.demand_by_hour), tuple(state.peak_hours), RATES_FROM_DEMAND, carbon_source, left_out
    )
