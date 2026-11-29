"""Demand providers: live (EIA + Open-Meteo) with a short-lived disk cache in front of it.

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
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable

import pandas as pd
import requests
from dotenv import load_dotenv

from demand.types import REGIONS, DemandProvider, DemandSeries, ProviderError, Region

load_dotenv()

EIA_REGION_DATA_URL = "https://api.eia.gov/v2/electricity/rto/region-data/data/"
EIA_FUEL_TYPE_URL = "https://api.eia.gov/v2/electricity/rto/fuel-type-data/data/"
OPEN_METEO_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
OPEN_METEO_ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
OPEN_METEO_PREVIOUS_RUNS_URL = "https://previous-runs-api.open-meteo.com/v1/forecast"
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


def fetch_eia_fuel_mix(
    region: Region,
    start: pd.Timestamp,
    end: pd.Timestamp,
    api_key: str | None = None,
    get: HttpGet = requests.get,
    retries: int = 4,
    retry_wait_s: float = 3.0,
) -> pd.DataFrame:
    """Hourly generation (MW) by EIA fuel code for [start, end): one column per fuel, UTC index.

    Source: EIA-930 `fuel-type-data` for the region's balancing authority. A fuel with no value in an hour is NaN.
    """
    _check_utc(start, end)
    api_key = api_key or os.environ.get("EIA_API_KEY")
    if not api_key:
        raise ProviderError("EIA_API_KEY is not set")
    rows: list[dict] = []
    offset = 0
    while True:
        params = {
            "api_key": api_key,
            "frequency": "hourly",
            "data[0]": "value",
            "facets[respondent][]": region.eia_respondent,
            "start": start.tz_convert("UTC").strftime("%Y-%m-%dT%H"),
            "end": (end - pd.Timedelta(hours=1)).tz_convert("UTC").strftime("%Y-%m-%dT%H"),
            "sort[0][column]": "period",
            "sort[0][direction]": "asc",
            "offset": offset,
            "length": EIA_PAGE_SIZE,
        }
        for attempt in range(retries):  # EIA is sometimes slow on large pages: retry before giving up
            try:
                response = get(EIA_FUEL_TYPE_URL, params=params, timeout=TIMEOUT_S * 2)
                response.raise_for_status()
                body = response.json()["response"]
                page = body["data"]
                total = int(body["total"])
                break
            except (requests.RequestException, KeyError, ValueError, TypeError) as exc:
                if attempt == retries - 1:
                    raise ProviderError(f"EIA fuel-mix request failed: {exc}") from exc
                time.sleep(retry_wait_s * (attempt + 1))
        rows.extend(page)
        offset += len(page)
        if not page or offset >= total:
            break
    if not rows:
        return pd.DataFrame(index=pd.DatetimeIndex([], tz="UTC"))
    frame = pd.DataFrame(rows)
    frame["timestamp"] = pd.to_datetime(frame["period"], format="%Y-%m-%dT%H", utc=True)
    frame["value"] = pd.to_numeric(frame["value"], errors="coerce")
    wide = frame.pivot_table(index="timestamp", columns="fueltype", values="value", aggfunc="last")
    wide.columns.name = None
    wide.index.name = None
    return wide.sort_index()


def _parse_open_meteo(
    body: dict | list, n_points: int, variable: str = "temperature_2m", name: str = "temp_c", require_all: bool = False
) -> pd.Series:
    """Equal-weighted mean of `variable` across points -> hourly UTC series.

    With `require_all`, an hour is NaN unless every point has a value, so a partly missing hour is never a
    mean of fewer cities (which would quietly change what the number means).
    """
    bodies = body if isinstance(body, list) else [body]
    if len(bodies) != n_points:
        raise ProviderError(f"Open-Meteo returned {len(bodies)} points, expected {n_points}")
    series = []
    for entry in bodies:
        hourly = entry["hourly"]
        index = pd.to_datetime(hourly["time"], utc=True)
        series.append(pd.Series(hourly[variable], index=index, dtype="float64"))
    frame = pd.concat(series, axis=1)
    mean = frame.mean(axis=1)
    if require_all:
        mean = mean.where(frame.notna().all(axis=1))
    mean.name = name
    return mean


def _open_meteo_call(
    url: str,
    region: Region,
    params: dict,
    get: HttpGet,
    variable: str = "temperature_2m",
    name: str = "temp_c",
    require_all: bool = False,
) -> pd.Series:
    points = region.weather_points
    full = {
        "latitude": ",".join(str(p[1]) for p in points),
        "longitude": ",".join(str(p[2]) for p in points),
        "hourly": variable,
        "timezone": "UTC",
        **params,
    }
    try:
        response = get(url, params=full, timeout=TIMEOUT_S)
        response.raise_for_status()
        return _parse_open_meteo(response.json(), len(points), variable, name, require_all)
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


def fetch_open_meteo_previous_runs(
    region: Region,
    start: pd.Timestamp,
    end: pd.Timestamp,
    variable: str = "temperature_2m_previous_day1",
    name: str = "temp_fc_c",
    get: HttpGet = requests.get,
    pause_s: float = 1.0,
) -> pd.DataFrame:
    """Archived temperature *forecasts* for [start, end), one year per request, as column `name`.

    The default `temperature_2m_previous_day1` is, per Open-Meteo, the value predicted 24 hours before the valid
    time (a fixed 24 h lead). It exists only from 2021-03 on and has gaps; hours where any city's value is
    missing are NaN (see scripts/audit_forecast_weather.py for coverage). Pass `variable="temperature_2m"` for the
    same source's own analysis. `end` is clamped to today (UTC); `pause_s` spaces requests politely.
    """
    _check_utc(start, end)
    end = min(end, pd.Timestamp.now(tz="UTC").floor("D"))
    parts = []
    cursor = start.floor("D")
    while cursor < end:
        chunk_end = min(cursor + pd.DateOffset(years=1), end)
        if parts and pause_s:
            time.sleep(pause_s)
        parts.append(
            _open_meteo_call(
                OPEN_METEO_PREVIOUS_RUNS_URL,
                region,
                {
                    "start_date": cursor.strftime("%Y-%m-%d"),
                    "end_date": (chunk_end - pd.Timedelta(days=1)).strftime("%Y-%m-%d"),
                },
                get,
                variable=variable,
                name=name,
                require_all=True,
            )
        )
        cursor = chunk_end
    if not parts:
        return pd.DataFrame(columns=[name], index=pd.DatetimeIndex([], tz="UTC"))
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


class ResilientProvider:
    """live -> most recent cached copy (if under `max_stale_s` old) -> raises ProviderError.

    The disk cache is a fallback only: every call tries live data first, so the cache is never served while
    live data is available. (Streamlit's in-memory cache in ui/ui_common.py limits how often that happens.)
    """

    name = "resilient"

    def __init__(
        self,
        live: DemandProvider | None = None,
        cache: DiskCache | None = None,
        max_stale_s: int = 24 * 3600,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self.live = live or LiveProvider()
        self.cache = cache or DiskCache()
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
        raise ProviderError(f"{reason}; no recent cached data to fall back on")


def _region(code: str) -> Region:
    try:
        return REGIONS[code]
    except KeyError as exc:
        raise ProviderError(f"unknown region {code!r}") from exc


def get_provider() -> DemandProvider:
    """The default chain used by the app."""
    return ResilientProvider()
