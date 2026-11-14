"""Grid-stress classification and the 'what would shifting load do' arithmetic.

Stress rule (documented, deliberately simple): compare demand with the distribution of
historical demand in the same season (month +-1) across the history snapshot:
  normal  < 75th percentile  |  elevated 75th-90th  |  strained >= 90th percentile.
Percentiles, not absolute MW, so it keeps working as baseline load grows.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

ELEVATED_Q, STRAINED_Q = 0.75, 0.90
LEVELS = ("normal", "elevated", "strained")


def seasonal_thresholds(history_demand: pd.Series, month: int) -> tuple[float, float]:
    """(elevated, strained) MW thresholds for demand in `month` +-1, from history."""
    months = [(month - 2) % 12 + 1, month, month % 12 + 1]
    pool = history_demand[history_demand.index.month.isin(months)].dropna()
    return float(pool.quantile(ELEVATED_Q)), float(pool.quantile(STRAINED_Q))


def stress_level(demand_mw: float, thresholds: tuple[float, float]) -> str:
    elevated, strained = thresholds
    return "strained" if demand_mw >= strained else "elevated" if demand_mw >= elevated else "normal"


def stress_fraction(demand_mw: float, thresholds: tuple[float, float], floor_mw: float) -> float:
    """0..1 position between `floor_mw` and the strained threshold (drives the visual intensity)."""
    return float(np.clip((demand_mw - floor_mw) / (thresholds[1] - floor_mw), 0.0, 1.0))


@dataclass(frozen=True)
class ShiftEffect:
    peak_hours: list[int]  # local hours of the day's highest forecast demand
    peak_kw_before: float  # household kW averaged over those hours
    peak_kw_after: float
    kwh_moved_out_of_peak: float

    @property
    def peak_kw_avoided(self) -> float:
        return self.peak_kw_before - self.peak_kw_after

    def avoided_mw_if_homes(self, homes: int) -> float:
        """Pure arithmetic scaling: avoided kW per home x homes. Hypothetical, not a prediction."""
        return self.peak_kw_avoided * homes / 1000.0


def shift_effect(
    demand_by_hour: list[float], before_kw: list[float], after_kw: list[float], n_peak_hours: int = 4
) -> ShiftEffect:
    """Household load in the day's `n_peak_hours` highest-demand hours, before vs. after a schedule change."""
    peak_hours = sorted(int(h) for h in np.argsort(demand_by_hour)[-n_peak_hours:])
    before = float(np.mean([before_kw[h] for h in peak_hours]))
    after = float(np.mean([after_kw[h] for h in peak_hours]))
    moved = float(sum(max(0.0, before_kw[h] - after_kw[h]) for h in peak_hours))
    return ShiftEffect(peak_hours, before, after, moved)
