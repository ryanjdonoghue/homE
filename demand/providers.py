"""Demand providers: live (EIA + Open-Meteo), simulated, and a fallback chain.

Sources, checked against their docs/live responses on 2026-11-03:
- EIA Open Data v2, route ``electricity/rto/region-data``: hourly demand (type ``D``) and
  PJM's day-ahead demand forecast (type ``DF``) by balancing authority, UTC periods, free
  API key, JSON capped at 5,000 rows per call (paginate with ``offset``/``length``).
- Open-Meteo forecast + historical archive APIs: no key, free tier is non-commercial,
  CC-BY 4.0 (attribution required), 600 calls/min and 10,000/day per IP.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable

import pandas as pd
import requests
from dotenv import load_dotenv

from demand.types import REGIONS, DemandProvider, DemandSeries, ProviderError, Region

load_dotenv()

EIA_REGION_DATA_URL = "https://api.eia.gov/v2/electricity/rto/region-data/data/"
OPEN_METEO_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
OPEN_METEO_ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
EIA_PAGE_SIZE = 5000
TIMEOUT_S = 15

HttpGet = Callable[..., requests.Response]
CACHE_DIR = Path(__file__).resolve().parents[1] / ".cache"


def _hours(start: pd.Timestamp, end: pd.Timestamp) -> pd.DatetimeIndex:
    return pd.date_range(start, end, freq="h", inclusive="left")


def _check_utc(*stamps: pd.Timestamp) -> None:
    for stamp in stamps:
        if stamp.tzinfo is None:
            raise ValueError("timestamps must be timezone-aware (UTC)")


# --------------------------------------------------------------------------- fetchers


def fetch_eia_hourly(
    region: Region,
    start: pd.Timestamp,
    end: pd.Timestamp,
    types: Iterable[str] = ("D",),
    api_key: str | None = None,
    get: HttpGet = requests.get,
) -> pd.DataFrame:
    """Hourly EIA values for [start, end) as columns ``demand_mw`` (D) and ``df_mw`` (DF)."""
    _check_utc(start, end)
    api_key = api_key or os.environ.get("EIA_API_KEY")
    if not api_key:
        raise ProviderError("EIA_API_KEY is not set")
    types = tuple(types)
    rows: list[dict] = []
    offset = 0
    while True:
        params = {
            "api_key": api_key,
            "frequency": "hourly",
            "data[0]": "value",
            "facets[respondent][]": region.eia_respondent,
            "facets[type][]": list(types),
            "start": start.tz_convert("UTC").strftime("%Y-%m-%dT%H"),
            "end": (end - pd.Timedelta(hours=1)).tz_convert("UTC").strftime("%Y-%m-%dT%H"),
            "sort[0][column]": "period",
            "sort[0][direction]": "asc",
            "offset": offset,
            "length": EIA_PAGE_SIZE,
        }
        try:
            response = get(EIA_REGION_DATA_URL, params=params, timeout=TIMEOUT_S)
            response.raise_for_status()
            body = response.json()["response"]
            page = body["data"]
            total = int(body["total"])
        except (requests.RequestException, KeyError, ValueError, TypeError) as exc:
            raise ProviderError(f"EIA request failed: {exc}") from exc
        rows.extend(page)
        offset += len(page)
        if not page or offset >= total:
            break
    if not rows:
        return pd.DataFrame(columns=["demand_mw"], index=pd.DatetimeIndex([], tz="UTC"))
    frame = pd.DataFrame(rows)
    frame["timestamp"] = pd.to_datetime(frame["period"], format="%Y-%m-%dT%H", utc=True)
    frame["value"] = pd.to_numeric(frame["value"], errors="coerce")
    wide = frame.pivot_table(index="timestamp", columns="type", values="value", aggfunc="last")
    wide = wide.rename(columns={"D": "demand_mw", "DF": "df_mw"})
    wide.index.name = None
    return wide.sort_index()


def _parse_open_meteo(body: dict | list, n_points: int) -> pd.Series:
    """Equal-weighted mean temperature across points -> hourly UTC series."""
    bodies = body if isinstance(body, list) else [body]
    if len(bodies) != n_points:
        raise ProviderError(f"Open-Meteo returned {len(bodies)} points, expected {n_points}")
    series = []
    for entry in bodies:
        hourly = entry["hourly"]
        index = pd.to_datetime(hourly["time"], utc=True)
        series.append(pd.Series(hourly["temperature_2m"], index=index, dtype="float64"))
    mean = pd.concat(series, axis=1).mean(axis=1)
    mean.name = "temp_c"
    return mean


def _open_meteo_call(url: str, region: Region, params: dict, get: HttpGet) -> pd.Series:
    points = region.weather_points
    full = {
        "latitude": ",".join(str(p[1]) for p in points),
        "longitude": ",".join(str(p[2]) for p in points),
        "hourly": "temperature_2m",
        "timezone": "UTC",
        **params,
    }
    try:
        response = get(url, params=full, timeout=TIMEOUT_S)
        response.raise_for_status()
        return _parse_open_meteo(response.json(), len(points))
    except (requests.RequestException, KeyError, ValueError, TypeError) as exc:
        raise ProviderError(f"Open-Meteo request failed: {exc}") from exc


def fetch_open_meteo_archive(
    region: Region, start: pd.Timestamp, end: pd.Timestamp, get: HttpGet = requests.get
) -> pd.DataFrame:
    """Historical (ERA5 reanalysis) temperature for [start, end), fetched one year at a time."""
    _check_utc(start, end)
    parts = []
    cursor = start.floor("D")
    while cursor < end:
        chunk_end = min(cursor + pd.DateOffset(years=1), end)
        parts.append(
            _open_meteo_call(
                OPEN_METEO_ARCHIVE_URL,
                region,
                {
                    "start_date": cursor.strftime("%Y-%m-%d"),
                    "end_date": (chunk_end - pd.Timedelta(days=1)).strftime("%Y-%m-%d"),
                },
                get,
            )
        )
        cursor = chunk_end
    temp = pd.concat(parts)
    temp = temp[~temp.index.duplicated()].sort_index()
    return temp.loc[(temp.index >= start) & (temp.index < end)].to_frame()


def fetch_open_meteo_recent(
    region: Region, start: pd.Timestamp, end: pd.Timestamp, now: pd.Timestamp, get: HttpGet = requests.get
) -> pd.DataFrame:
    """Recent observations/analysis plus forecast temperature (up to 92 days back, 16 ahead)."""
    _check_utc(start, end, now)
    past_days = int(max(0, (now.floor("D") - start.floor("D")).days)) + 1
    forecast_days = int(max(1, (end.floor("D") - now.floor("D")).days)) + 1
    if past_days > 92 or forecast_days > 16:
        raise ProviderError("window outside Open-Meteo's recent range (92 days back, 16 ahead)")
    temp = _open_meteo_call(
        OPEN_METEO_FORECAST_URL, region, {"past_days": past_days, "forecast_days": forecast_days}, get
    )
    return temp.loc[(temp.index >= start) & (temp.index < end)].to_frame()


# --------------------------------------------------------------------------- cache


class DiskCache:
    """Latest series per region on disk (CSV + JSON metadata). Safe to delete."""

    def __init__(self, directory: Path = CACHE_DIR) -> None:
        self.directory = directory

    def _paths(self, region: str) -> tuple[Path, Path]:
        return self.directory / f"{region}_series.csv", self.directory / f"{region}_meta.json"

    def write(self, series: DemandSeries) -> None:
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            data_path, meta_path = self._paths(series.region)
            series.data.to_csv(data_path, index_label="timestamp_utc")
            meta_path.write_text(json.dumps({"fetched_at": series.fetched_at.isoformat()}))
        except OSError:
            pass  # a cache that can't be written must never break the app

    def read(self, region: str) -> tuple[pd.DataFrame, datetime] | None:
        data_path, meta_path = self._paths(region)
        try:
            data = pd.read_csv(data_path, index_col="timestamp_utc", parse_dates=True)
            fetched_at = datetime.fromisoformat(json.loads(meta_path.read_text())["fetched_at"])
        except (OSError, ValueError, KeyError):
            return None
        data.index = pd.DatetimeIndex(data.index).tz_convert("UTC") if data.index.tz else data.index.tz_localize("UTC")
        return data, fetched_at


# --------------------------------------------------------------------------- providers


class LiveProvider:
    """EIA demand + Open-Meteo temperature for a window around 'now'."""

    name = "live"

    def __init__(self, get: HttpGet = requests.get, now: Callable[[], pd.Timestamp] | None = None) -> None:
        self._get = get
        self._now = now or (lambda: pd.Timestamp.now(tz="UTC"))

    def get_series(self, region: str, start: pd.Timestamp, end: pd.Timestamp) -> DemandSeries:
        _check_utc(start, end)
        reg = _region(region)
        now = self._now()
        observed_end = min(end, now.floor("h") + pd.Timedelta(hours=1))
        demand = fetch_eia_hourly(reg, start, observed_end, get=self._get)
        temp = fetch_open_meteo_recent(reg, start, end, now, get=self._get)
        index = _hours(start, end)
        data = pd.DataFrame(index=index)
        data["demand_mw"] = demand["demand_mw"].reindex(index) if "demand_mw" in demand else float("nan")
        data["temp_c"] = temp["temp_c"].reindex(index)
        if data["demand_mw"].notna().sum() == 0:
            raise ProviderError("EIA returned no demand rows for the requested window")
        return DemandSeries(data, region, "live", now.to_pydatetime())


class SimulatedProvider:
    """Fitted-seasonal simulator behind the provider interface (works offline)."""

    name = "simulated"

    def __init__(self, seed: int | None = None) -> None:
        self._seed = seed

    def get_series(self, region: str, start: pd.Timestamp, end: pd.Timestamp) -> DemandSeries:
        from demand.simulator import get_simulator  # lazy: fitting reads the history snapshot

        _check_utc(start, end)
        _region(region)
        sim = get_simulator()
        # Seed from the window start by default so repeated page loads show the same "day".
        seed = self._seed if self._seed is not None else int(start.floor("D").timestamp()) % (2**31)
        data = sim.simulate(start, end, seed=seed)
        return DemandSeries(
            data, region, "simulated", datetime.now(timezone.utc), note="Statistical simulation, not measured data"
        )


class ResilientProvider:
    """live (fresh cache within TTL) -> stale cache -> simulated. Never raises for data reasons."""

    name = "resilient"

    def __init__(
        self,
        live: DemandProvider | None = None,
        simulated: DemandProvider | None = None,
        cache: DiskCache | None = None,
        ttl_s: int = 600,
        max_stale_s: int = 24 * 3600,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self.live = live or LiveProvider()
        self.simulated = simulated or SimulatedProvider()
        self.cache = cache or DiskCache()
        self.ttl_s = ttl_s
        self.max_stale_s = max_stale_s
        self._now = now or (lambda: datetime.now(timezone.utc))

    def _from_cache(self, region: str, start: pd.Timestamp, end: pd.Timestamp, max_age_s: int) -> DemandSeries | None:
        cached = self.cache.read(region)
        if cached is None:
            return None
        data, fetched_at = cached
        if (self._now() - fetched_at).total_seconds() > max_age_s:
            return None
        index = _hours(start, end)
        window = data.reindex(index)
        # Require the cache to cover the window, otherwise the gaps would be silent.
        if window["temp_c"].notna().mean() < 0.9 or data["demand_mw"].reindex(index).notna().sum() == 0:
            return None
        return DemandSeries(window, region, "cached", fetched_at)

    def get_series(self, region: str, start: pd.Timestamp, end: pd.Timestamp) -> DemandSeries:
        fresh = self._from_cache(region, start, end, self.ttl_s)
        if fresh is not None:
            return DemandSeries(fresh.data, region, "live", fresh.fetched_at, note="served from cache within TTL")
        try:
            series = self.live.get_series(region, start, end)
            self.cache.write(series)
            return series
        except (ProviderError, requests.RequestException) as exc:
            reason = f"live data unavailable ({exc})"
        stale = self._from_cache(region, start, end, self.max_stale_s)
        if stale is not None:
            stale.note = f"{reason}; showing cached data"
            return stale
        series = self.simulated.get_series(region, start, end)
        series.note = f"{reason}; showing simulated data"
        return series


def _region(code: str) -> Region:
    try:
        return REGIONS[code]
    except KeyError as exc:
        raise ProviderError(f"unknown region {code!r}") from exc


def get_provider() -> DemandProvider:
    """The default chain used by the app."""
    return ResilientProvider()
