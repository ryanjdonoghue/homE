"""Grid-stress classification.

Stress rule (documented, deliberately simple): compare demand with the distribution of
historical demand in the same months (this calendar month +-1) across the history snapshot:
  normal  < 75th percentile  |  elevated 75th-90th  |  strained >= 90th percentile.
Percentiles, not absolute MW, so it keeps working as baseline load grows.
"""

from __future__ import annotations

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
