"""Realistic grid-demand simulator fitted to the historical PJM snapshot.

Structure (see docs/METHODS.md):
  temperature = seasonal/diurnal climatology (harmonic regression) + AR(1) anomaly
                + occasional heat waves / cold snaps
  log demand  = fitted calendar x temperature regression (demand.features)
                + AR(1) residual + occasional evening-ramp events
Parameters are *fitted* from demand/history/pjm_hourly.csv; the event frequencies and
sizes are documented assumptions (not fitted) and are listed in EVENT_PARAMS.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.signal import lfilter

from demand.features import design_matrix, fit_log_ols, local_calendar
from demand.types import REGIONS

HISTORY_PATH = Path(__file__).parent / "history" / "pjm_hourly.csv"

# Assumed (not fitted) event parameters.
EVENT_PARAMS = {
    "heatwave_start_prob_per_summer_day": 0.008,  # Jun-Aug (AR(1) anomalies already make some heat)
    "heatwave_days": (3, 5),
    "heatwave_anomaly_c": (2.0, 4.0),
    "coldsnap_start_prob_per_winter_day": 0.008,  # Dec-Feb
    "coldsnap_days": (2, 4),
    "coldsnap_anomaly_c": (-6.0, -3.0),
    "evening_ramp_prob_per_day": 0.04,
    "evening_ramp_boost": (0.03, 0.07),  # fractional extra load, local 17:00-21:00
}


def _climatology_matrix(index: pd.DatetimeIndex, tz: str) -> np.ndarray:
    local = index.tz_convert(tz)
    doy = 2 * np.pi * local.day_of_year.to_numpy() / 365.25
    hr = 2 * np.pi * (local.hour.to_numpy() + local.minute.to_numpy() / 60) / 24
    seas = [np.cos(doy), np.sin(doy), np.cos(2 * doy), np.sin(2 * doy)]
    diur = [np.cos(hr), np.sin(hr), np.cos(2 * hr), np.sin(2 * hr)]
    inter = [seas[0] * diur[0], seas[0] * diur[1], seas[1] * diur[0], seas[1] * diur[1]]
    return np.column_stack([np.ones(len(index)), *seas, *diur, *inter])


def _season_basis(index: pd.DatetimeIndex, tz: str) -> np.ndarray:
    doy = 2 * np.pi * index.tz_convert(tz).day_of_year.to_numpy() / 365.25
    return np.column_stack([np.ones(len(index)), np.cos(doy), np.sin(doy)])


def _ar1(n: int, phi: float, innovation_sd: float, rng: np.random.Generator) -> np.ndarray:
    """Stationary AR(1) draw of length n."""
    noise = rng.normal(0.0, innovation_sd, n)
    noise[0] = rng.normal(0.0, innovation_sd / np.sqrt(1 - phi**2))
    return lfilter([1.0], [1.0, -phi], noise)


def _lag1(x: np.ndarray) -> float:
    x = x - x.mean()
    return float((x[1:] * x[:-1]).sum() / (x * x).sum())


@dataclass
class Simulator:
    region: str
    beta: np.ndarray
    temp_beta: np.ndarray
    phi_demand: float
    sd_demand_resid: float
    phi_temp: float
    sd_temp_beta: np.ndarray  # seasonal std-dev of the temperature anomaly (harmonic in day of year)
    t0: pd.Timestamp

    @classmethod
    def fit(cls, history: pd.DataFrame, region: str = "PJM") -> "Simulator":
        tz = REGIONS[region].timezone
        t0 = history.index.min()
        X = design_matrix(history.index, history["temp_c"], tz, t0)
        beta = fit_log_ols(X, history["demand_mw"])
        resid = (np.log(history["demand_mw"]) - X.to_numpy() @ beta).dropna().to_numpy()

        C = _climatology_matrix(history.index, tz)
        temp_beta, *_ = np.linalg.lstsq(C, history["temp_c"].to_numpy(), rcond=None)
        temp_resid = history["temp_c"].to_numpy() - C @ temp_beta
        # Anomaly spread is seasonal (winter varies far more than summer): regress |resid| on harmonics,
        # scaled by sqrt(pi/2) so it estimates the standard deviation of a normal variable.
        B = _season_basis(history.index, tz)
        sd_beta, *_ = np.linalg.lstsq(B, np.abs(temp_resid) * np.sqrt(np.pi / 2), rcond=None)
        unit_resid = temp_resid / np.maximum(B @ sd_beta, 0.5)
        return cls(region, beta, temp_beta, _lag1(resid), float(resid.std()), _lag1(unit_resid), sd_beta, t0)

    def _events(self, local_days: pd.DatetimeIndex, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
        """Per-day temperature anomaly (C) and evening-ramp boost, indexed like local_days."""
        p = EVENT_PARAMS
        n = len(local_days)
        temp_anomaly = np.zeros(n)
        month = local_days.month.to_numpy()
        for i in range(n):
            if month[i] in (6, 7, 8) and rng.random() < p["heatwave_start_prob_per_summer_day"]:
                length = int(rng.integers(p["heatwave_days"][0], p["heatwave_days"][1] + 1))
                amp = rng.uniform(*p["heatwave_anomaly_c"])
                ramp = np.sin(np.linspace(0, np.pi, length + 2))[1:-1]
                temp_anomaly[i : i + length] += (amp * ramp)[: n - i]
            elif month[i] in (12, 1, 2) and rng.random() < p["coldsnap_start_prob_per_winter_day"]:
                length = int(rng.integers(p["coldsnap_days"][0], p["coldsnap_days"][1] + 1))
                amp = rng.uniform(*p["coldsnap_anomaly_c"])
                ramp = np.sin(np.linspace(0, np.pi, length + 2))[1:-1]
                temp_anomaly[i : i + length] += (amp * ramp)[: n - i]
        boost = np.where(
            rng.random(n) < p["evening_ramp_prob_per_day"], rng.uniform(*p["evening_ramp_boost"], n), 0.0
        )
        return temp_anomaly, boost

    def simulate(self, start: pd.Timestamp, end: pd.Timestamp, seed: int = 0) -> pd.DataFrame:
        """Hourly ``demand_mw`` and ``temp_c`` for [start, end) on a UTC index."""
        tz = REGIONS[self.region].timezone
        rng = np.random.default_rng(seed)
        warmup = pd.Timedelta(hours=24)  # rolling-24h temperature feature needs history
        full = pd.date_range(start - warmup, end, freq="h", inclusive="left")
        n = len(full)

        # Events are drawn per local calendar day, then broadcast to hours.
        local = full.tz_convert(tz)
        day_keys = local.normalize()
        days = pd.DatetimeIndex(day_keys.unique())
        d_anom, d_boost = self._events(days, rng)
        day_pos = pd.Index(days).get_indexer(day_keys)
        temp = (
            _climatology_matrix(full, tz) @ self.temp_beta
            + np.maximum(_season_basis(full, tz) @ self.sd_temp_beta, 0.5)
            * _ar1(n, self.phi_temp, np.sqrt(1 - self.phi_temp**2), rng)
            + d_anom[day_pos]
        )
        temp_s = pd.Series(temp, index=full)

        X = design_matrix(full, temp_s, tz, self.t0)
        log_demand = X.to_numpy() @ self.beta + _ar1(
            n, self.phi_demand, self.sd_demand_resid * np.sqrt(1 - self.phi_demand**2), rng
        )
        evening = ((local.hour >= 17) & (local.hour < 21)).astype(float)
        ramp = np.log1p(d_boost[day_pos] * evening)
        demand = np.exp(log_demand + ramp)
        out = pd.DataFrame({"demand_mw": demand, "temp_c": temp}, index=full)
        return out.loc[(out.index >= start)]


def load_history(path: Path = HISTORY_PATH) -> pd.DataFrame:
    return pd.read_csv(path, index_col=0, parse_dates=True)


@lru_cache(maxsize=1)
def get_simulator() -> Simulator:
    return Simulator.fit(load_history())
