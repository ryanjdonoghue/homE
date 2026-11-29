"""Demand -> fuel mix -> carbon intensity: how PJM's generation shifts when demand differs from yesterday.

The model has one learned number per fuel: how many MW more (or less) that fuel generates for every extra MW of
demand, estimated from six years of hourly PJM data as the slope of "change in the fuel's generation over 24 h" on
"change in demand over 24 h". It is an empirical merit order: gas and coal take most of any extra demand.

Prediction for an hour t:   fuel(t) = fuel(t - 24 h)  +  slope x ( demand(t) - demand(t - 24 h) )
so yesterday's observed mix is the starting point (it carries the wind, solar, outage and fuel-price state of the
grid, which demand cannot tell us) and the demand forecast moves it up or down the merit order. This is for hours
whose t - 24 h has been observed, i.e. today's curve. Predicted MW are turned into intensity with the factors the
live curve uses (core/impact.py), so modelled and observed curves are directly comparable.

Scored against "yesterday's curve" and other baselines on held-out months in forecast/evaluate_fuel_mix.py.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from core.impact import EMISSIONS_LB_PER_MWH

FUELS = ("COL", "NG", "NUC", "OIL", "OTH", "SUN", "WAT", "WND")  # what PJM reports; see docs/METHODS.md
LAG_HOURS = 24
LAG = pd.Timedelta(hours=LAG_HOURS)


def _day_before(series: pd.Series, index: pd.DatetimeIndex) -> pd.Series:
    """The value 24 hours earlier, looked up by time (not by position) so gaps in `series` cannot misalign it."""
    return series.shift(freq=LAG).reindex(index)


def intensity_from_mix(mix: pd.DataFrame) -> pd.Series:
    """lb CO2 per kWh for each row of a generation-by-fuel frame (MW), over fuels with a published factor."""
    cols = [f for f in mix.columns if f in EMISSIONS_LB_PER_MWH]
    counted = mix[cols].clip(lower=0)
    total = counted.sum(axis=1)
    lb = sum(counted[f] * EMISSIONS_LB_PER_MWH[f] for f in cols)
    return (lb / total.where(total > 0)) / 1000.0


class DemandResponse:
    """Per-fuel MW of generation per MW of demand change, and the predictions built on it."""

    def __init__(self) -> None:
        self.slopes: pd.Series | None = None

    def fit(self, demand: pd.Series, mix: pd.DataFrame) -> "DemandResponse":
        """Least-squares slope of each fuel's 24 h change on demand's 24 h change (with an intercept, which is not
        used when predicting: a persistent drift is carried by yesterday's mix, not by the slope)."""
        d_change = demand - _day_before(demand, demand.index)
        slopes = {}
        for fuel in FUELS:
            change = mix[fuel].reindex(demand.index) - _day_before(mix[fuel], demand.index)
            ok = d_change.notna() & change.notna()
            slopes[fuel] = float(np.polyfit(d_change[ok], change[ok], 1)[0])
        self.slopes = pd.Series(slopes)
        return self

    def predict_mix(self, demand: pd.Series, observed_demand: pd.Series, observed_mix: pd.DataFrame) -> pd.DataFrame:
        """Predicted MW by fuel for each hour of `demand` (observed or forecast). `observed_demand` and
        `observed_mix` are the observations 24 h earlier; hours whose t - 24 h was not observed come out NaN."""
        assert self.slopes is not None, "fit() first"
        idx = demand.index
        change = demand - _day_before(observed_demand, idx)
        return pd.DataFrame(
            {
                fuel: (_day_before(observed_mix[fuel], idx) + self.slopes[fuel] * change).clip(lower=0)
                for fuel in FUELS
            },
            index=idx,
        )

    def predict_intensity(self, demand: pd.Series, observed_demand: pd.Series, observed_mix: pd.DataFrame) -> pd.Series:
        return intensity_from_mix(self.predict_mix(demand, observed_demand, observed_mix)).rename("lb_per_kwh")
