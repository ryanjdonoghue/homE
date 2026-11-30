"""Fuel-cost price model: what the next megawatt-hour costs to generate at a given demand, from fuel prices.

In a merit-order market the price tracks the cost of the generators at the margin, and which fuels are at the margin
depends on how high demand is. Two measured ingredients, no assumed supply curve:
  1. Who supplies the next MW, by demand level. For each band of demand (quintile-style bands of the training years),
     the slope of each fuel's 24-hour change in generation on the 24-hour change in demand, from PJM's hourly fuel
     mix (the same measurement as forecast/fuel_mix.py, but within a band). At low demand it is mostly gas and coal;
     at the top of the range petroleum peakers appear.
  2. What each fuel costs per MWh: delivered fuel cost ($/MMBtu, EIA, demand/fuel_costs.py) x average heat rate
     (MMBtu/MWh, EIA Table 8.1, core/impact.py).
Price($/MWh) = sum over gas, coal, petroleum of (share of the next MW) x (fuel cost per MWh), interpolated between
the bands' centres so it varies smoothly with demand. Fuels with no fuel cost
(hydro, wind, solar, nuclear, "other") take a share of the next MW at zero cost, which dilutes the price.

What it leaves out, on purpose and in the docs: variable O&M, start-up and no-load costs, congestion and losses,
scarcity pricing, and capacity or ancillary charges. It is an estimate of the energy cost, not a market price, and
It is not scored against PJM's published prices (no price export is committed); see docs/ASSUMPTIONS.md.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from core.impact import HEAT_RATE_BTU_PER_KWH
from forecast.fuel_mix import FUELS, _day_before

PRICED_FUELS = ("NG", "COL", "OIL")
BAND_QUANTILES = (0, 0.2, 0.4, 0.6, 0.8, 0.9, 0.97, 1.0)  # finer at the top, where the peakers are
MMBTU_PER_MWH = {fuel: HEAT_RATE_BTU_PER_KWH[fuel] / 1000 for fuel in PRICED_FUELS}  # Btu/kWh x 1000 kWh/MWh / 1e6


class FuelCostPrice:
    def __init__(self) -> None:
        self.edges: np.ndarray | None = None
        self.shares: pd.DataFrame | None = None  # rows: demand band, columns: priced fuels

    def fit(self, demand: pd.Series, mix: pd.DataFrame) -> "FuelCostPrice":
        """Estimate, band by band, each fuel's share of the next MW from 24-hour changes in demand and generation."""
        self.edges = np.unique(np.quantile(demand.dropna(), BAND_QUANTILES))  # unique: a flat stretch can repeat an edge
        band = self._band(demand)
        d_change = demand - _day_before(demand, demand.index)
        rows = []
        for b in range(len(self.edges) - 1):
            in_band = (band == b) & d_change.notna()
            slopes = {}
            for fuel in FUELS:
                change = mix[fuel].reindex(demand.index) - _day_before(mix[fuel], demand.index)
                ok = in_band & change.notna()
                slopes[fuel] = float(np.polyfit(d_change[ok], change[ok], 1)[0])
            rows.append(slopes)
        slopes = pd.DataFrame(rows).clip(lower=0)  # a fuel that falls as demand rises is not supplying the next MW
        self.shares = slopes[list(PRICED_FUELS)].div(slopes.sum(axis=1), axis=0)
        return self

    def _band(self, demand: pd.Series) -> pd.Series:
        """Demand band 0..n-1 for each hour; demand outside the training range falls in the first or last band."""
        assert self.edges is not None, "fit() first"
        clipped = demand.clip(self.edges[0] + 1e-6, self.edges[-1] - 1e-6)
        return pd.Series(pd.cut(clipped, self.edges, labels=False), index=demand.index)

    def price_usd_per_mwh(self, demand: pd.Series, fuel_costs: pd.DataFrame) -> pd.Series:
        """Fuel-cost price for each hour of `demand` (UTC index). `fuel_costs` holds monthly $/MMBtu in columns NG,
        COL, OIL; an hour in a month newer than the last one published uses the last published month."""
        assert self.shares is not None and self.edges is not None, "fit() first"
        months = pd.DatetimeIndex([pd.Timestamp(t.year, t.month, 1, tz="UTC") for t in demand.index.tz_convert("UTC")])
        monthly = fuel_costs.reindex(fuel_costs.index.union(months.unique())).ffill()
        cost_per_mwh = monthly.loc[months, list(PRICED_FUELS)].to_numpy() * np.array([MMBTU_PER_MWH[f] for f in PRICED_FUELS])
        by_band = cost_per_mwh @ self.shares[list(PRICED_FUELS)].to_numpy().T  # each hour's price if demand sat in band b
        # Between band centres the price is interpolated, so it rises smoothly with demand instead of jumping at band
        # edges (a step price cannot tell a day's evening peak from its midday plateau).
        centres = (self.edges[:-1] + self.edges[1:]) / 2
        position = np.interp(demand.fillna(centres[0]).to_numpy(dtype=float), centres, np.arange(len(centres)))
        low = np.floor(position).astype(int).clip(0, len(centres) - 1)
        high = np.minimum(low + 1, len(centres) - 1)
        frac = position - low
        rows = np.arange(len(demand))
        price = by_band[rows, low] * (1 - frac) + by_band[rows, high] * frac
        price = np.where(demand.isna().to_numpy(), np.nan, price)
        return pd.Series(price, index=demand.index, name="usd_per_mwh")
