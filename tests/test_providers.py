"""Provider behaviour with the network mocked: parsing, pagination, caching, degradation."""

from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest
import requests

from demand.providers import (
    DiskCache,
    LiveProvider,
    ResilientProvider,
    fetch_eia_hourly,
    fetch_open_meteo_previous_runs,
)
from demand.types import REGIONS, DemandSeries, ProviderError

NOW = pd.Timestamp("2026-11-03 12:30", tz="UTC")
START = pd.Timestamp("2026-11-03 00:00", tz="UTC")
END = pd.Timestamp("2026-11-04 00:00", tz="UTC")


class FakeResponse:
    def __init__(self, body, status=200):
        self._body, self.status_code = body, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}")

    def json(self):
        return self._body


def eia_rows(start: pd.Timestamp, hours: int, types=("D",)):
    rows = []
    for h in range(hours):
        stamp = (start + pd.Timedelta(hours=h)).strftime("%Y-%m-%dT%H")
        for t in types:
            rows.append({"period": stamp, "respondent": "PJM", "type": t, "value": str(90000 + h + (500 if t == "DF" else 0))})
    return rows


def open_meteo_body(start: pd.Timestamp, hours: int, n_points: int):
    times = [(start + pd.Timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M") for h in range(hours)]
    bodies = [{"hourly": {"time": times, "temperature_2m": [10.0 + p] * hours}} for p in range(n_points)]
    return bodies if n_points > 1 else bodies[0]


def fake_get_factory(fail_eia=False, fail_weather=False, calls=None):
    n = len(REGIONS["PJM"].weather_points)

    def fake_get(url, params=None, timeout=None):
        if calls is not None:
            calls.append(url)
        if "eia.gov" in url:
            if fail_eia:
                raise requests.ConnectionError("down")
            offset = params["offset"]
            rows = eia_rows(START, 13)  # data observed through 12:00 UTC
            page = rows[offset : offset + 5]  # tiny pages to exercise pagination
            return FakeResponse({"response": {"total": str(len(rows)), "data": page}})
        if fail_weather:
            raise requests.Timeout("slow")
        return FakeResponse(open_meteo_body(START - pd.Timedelta(days=1), 24 * 3, n))

    return fake_get


def test_eia_pagination_and_parsing(monkeypatch):
    frame = fetch_eia_hourly(REGIONS["PJM"], START, START + pd.Timedelta(hours=13), api_key="x", get=fake_get_factory())
    assert len(frame) == 13
    assert frame["demand_mw"].iloc[0] == 90000 and frame.index[0] == START


def test_eia_requires_key(monkeypatch):
    monkeypatch.delenv("EIA_API_KEY", raising=False)
    with pytest.raises(ProviderError, match="EIA_API_KEY"):
        fetch_eia_hourly(REGIONS["PJM"], START, END, api_key=None, get=fake_get_factory())


def test_eia_http_error_becomes_provider_error():
    with pytest.raises(ProviderError):
        fetch_eia_hourly(REGIONS["PJM"], START, END, api_key="x", get=fake_get_factory(fail_eia=True))


def test_live_provider_marks_future_hours_unobserved(monkeypatch):
    monkeypatch.setenv("EIA_API_KEY", "x")
    series = LiveProvider(get=fake_get_factory(), now=lambda: NOW).get_series("PJM", START, END)
    assert series.source == "live" and len(series.data) == 24
    assert series.data["demand_mw"].iloc[:13].notna().all()
    assert series.data["demand_mw"].iloc[13:].isna().all()
    assert series.data["temp_c"].notna().all()
    assert series.data["temp_c"].iloc[0] == pytest.approx(12.5)  # mean of 10..15


def make_resilient(tmp_path, live_get, clock=None):
    return ResilientProvider(
        live=LiveProvider(get=live_get, now=lambda: NOW),
        cache=DiskCache(tmp_path),
        now=clock or (lambda: NOW.to_pydatetime()),
    )


def test_resilient_always_tries_live_first_even_when_cache_is_fresh(tmp_path, monkeypatch):
    monkeypatch.setenv("EIA_API_KEY", "x")
    calls: list[str] = []
    provider = make_resilient(tmp_path, fake_get_factory(calls=calls))
    first = provider.get_series("PJM", START, END)
    n_calls = len(calls)
    second = provider.get_series("PJM", START, END)
    assert first.source == "live" and second.source == "live"
    assert len(calls) > n_calls  # the fresh cache did not short-circuit the live request


def test_resilient_serves_stale_cache_when_live_fails(tmp_path, monkeypatch):
    monkeypatch.setenv("EIA_API_KEY", "x")
    make_resilient(tmp_path, fake_get_factory()).get_series("PJM", START, END)  # warm the cache
    later = lambda: (NOW + timedelta(hours=2)).to_pydatetime()  # an old copy, but within the 24 h limit
    degraded = make_resilient(tmp_path, fake_get_factory(fail_eia=True), clock=later).get_series("PJM", START, END)
    assert degraded.source == "cached"
    assert "unavailable" in degraded.note


def test_resilient_raises_when_live_fails_and_cache_is_empty(tmp_path, monkeypatch):
    monkeypatch.setenv("EIA_API_KEY", "x")
    with pytest.raises(ProviderError, match="no recent cached data"):
        make_resilient(tmp_path, fake_get_factory(fail_eia=True)).get_series("PJM", START, END)


def test_no_api_key_raises(tmp_path, monkeypatch):
    monkeypatch.delenv("EIA_API_KEY", raising=False)
    monkeypatch.setattr("demand.providers.os.environ", {})
    with pytest.raises(ProviderError):
        make_resilient(tmp_path, fake_get_factory()).get_series("PJM", START, END)


def test_stale_cache_too_old_is_ignored(tmp_path, monkeypatch):
    monkeypatch.setenv("EIA_API_KEY", "x")
    make_resilient(tmp_path, fake_get_factory()).get_series("PJM", START, END)
    much_later = lambda: (NOW + timedelta(days=3)).to_pydatetime()
    with pytest.raises(ProviderError):
        make_resilient(tmp_path, fake_get_factory(fail_eia=True), clock=much_later).get_series("PJM", START, END)


def test_unknown_region(monkeypatch):
    monkeypatch.setenv("EIA_API_KEY", "x")
    with pytest.raises(ProviderError):
        LiveProvider(get=fake_get_factory(), now=lambda: NOW).get_series("MARS", START, END)


# ---- archived day-ahead forecasts (Open-Meteo previous runs) -------------------------------------


def previous_runs_get_factory(missing=None, calls=None):
    """Fake previous-runs API: city p forecasts 10 + p degrees; `missing` = {(point, hour_offset)} are None."""
    n = len(REGIONS["PJM"].weather_points)
    missing = missing or set()

    def fake_get(url, params=None, timeout=None):
        assert "previous-runs-api" in url
        if calls is not None:
            calls.append(params)
        start = pd.Timestamp(params["start_date"], tz="UTC")
        end = pd.Timestamp(params["end_date"], tz="UTC") + pd.Timedelta(days=1)
        hours = int((end - start) / pd.Timedelta(hours=1))
        times = [(start + pd.Timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M") for h in range(hours)]
        variable = params["hourly"]
        bodies = [
            {"hourly": {"time": times, variable: [None if (p, h) in missing else 10.0 + p for h in range(hours)]}}
            for p in range(n)
        ]
        return FakeResponse(bodies)

    return fake_get


D0 = pd.Timestamp("2025-03-01", tz="UTC")


def test_previous_runs_returns_the_equal_weighted_mean_of_all_cities():
    n = len(REGIONS["PJM"].weather_points)
    frame = fetch_open_meteo_previous_runs(REGIONS["PJM"], D0, D0 + pd.Timedelta(days=2), get=previous_runs_get_factory(), pause_s=0)
    assert list(frame.columns) == ["temp_fc_c"] and len(frame) == 48
    assert frame["temp_fc_c"].iloc[0] == pytest.approx(10.0 + (n - 1) / 2)  # plain mean of 10, 11, ... 10 + n - 1
    assert frame.index[0] == D0 and frame.index.tz is not None


def test_previous_runs_hour_with_any_city_missing_is_nan_not_a_smaller_mean():
    frame = fetch_open_meteo_previous_runs(
        REGIONS["PJM"], D0, D0 + pd.Timedelta(days=1), get=previous_runs_get_factory(missing={(2, 5)}), pause_s=0
    )
    assert pd.isna(frame["temp_fc_c"].iloc[5])
    assert frame["temp_fc_c"].drop(frame.index[5]).notna().all()


def test_previous_runs_asks_for_the_day_one_variable_one_year_at_a_time():
    calls = []
    start = pd.Timestamp("2022-06-01", tz="UTC")
    frame = fetch_open_meteo_previous_runs(
        REGIONS["PJM"], start, pd.Timestamp("2024-02-01", tz="UTC"), get=previous_runs_get_factory(calls=calls), pause_s=0
    )
    assert len(calls) == 2 and all(c["hourly"] == "temperature_2m_previous_day1" for c in calls)
    assert calls[0]["start_date"] == "2022-06-01" and calls[0]["end_date"] == "2023-05-31"
    assert frame.index.is_unique and frame.index.min() == start and frame.index.max() < pd.Timestamp("2024-02-01", tz="UTC")


def test_previous_runs_can_fetch_the_same_sources_analysis():
    calls = []
    frame = fetch_open_meteo_previous_runs(
        REGIONS["PJM"], D0, D0 + pd.Timedelta(days=1), variable="temperature_2m", name="temp_an_c",
        get=previous_runs_get_factory(calls=calls), pause_s=0,
    )
    assert list(frame.columns) == ["temp_an_c"] and calls[0]["hourly"] == "temperature_2m"


def test_previous_runs_failure_is_a_provider_error():
    def boom(url, params=None, timeout=None):
        raise requests.Timeout("slow")

    with pytest.raises(ProviderError):
        fetch_open_meteo_previous_runs(REGIONS["PJM"], D0, D0 + pd.Timedelta(days=1), get=boom, pause_s=0)
