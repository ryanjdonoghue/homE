"""Provider behaviour with the network mocked: parsing, pagination, caching, degradation."""

from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest
import requests

from demand.providers import (
    DiskCache,
    LiveProvider,
    ResilientProvider,
    SimulatedProvider,
    fetch_eia_hourly,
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
        simulated=SimulatedProvider(seed=1),
        cache=DiskCache(tmp_path),
        now=clock or (lambda: NOW.to_pydatetime()),
    )


def test_resilient_live_then_ttl_cache_avoids_network(tmp_path, monkeypatch):
    monkeypatch.setenv("EIA_API_KEY", "x")
    calls: list[str] = []
    provider = make_resilient(tmp_path, fake_get_factory(calls=calls))
    first = provider.get_series("PJM", START, END)
    n_calls = len(calls)
    second = provider.get_series("PJM", START, END)
    assert first.source == "live" and second.source == "live"
    assert len(calls) == n_calls  # second call served from the cache within TTL


def test_resilient_serves_stale_cache_when_live_fails(tmp_path, monkeypatch):
    monkeypatch.setenv("EIA_API_KEY", "x")
    make_resilient(tmp_path, fake_get_factory()).get_series("PJM", START, END)  # warm the cache
    later = lambda: (NOW + timedelta(hours=2)).to_pydatetime()  # beyond TTL, within max stale
    degraded = make_resilient(tmp_path, fake_get_factory(fail_eia=True), clock=later).get_series("PJM", START, END)
    assert degraded.source == "cached"
    assert "unavailable" in degraded.note


def test_resilient_falls_back_to_simulation(tmp_path, monkeypatch):
    monkeypatch.setenv("EIA_API_KEY", "x")
    series = make_resilient(tmp_path, fake_get_factory(fail_eia=True)).get_series("PJM", START, END)
    assert series.source == "simulated"
    assert "simulated" in series.note
    assert series.data["demand_mw"].notna().all() and len(series.data) == 24


def test_no_api_key_degrades_to_simulation(tmp_path, monkeypatch):
    monkeypatch.delenv("EIA_API_KEY", raising=False)
    monkeypatch.setattr("demand.providers.os.environ", {})
    series = make_resilient(tmp_path, fake_get_factory()).get_series("PJM", START, END)
    assert series.source == "simulated"


def test_stale_cache_too_old_is_ignored(tmp_path, monkeypatch):
    monkeypatch.setenv("EIA_API_KEY", "x")
    make_resilient(tmp_path, fake_get_factory()).get_series("PJM", START, END)
    much_later = lambda: (NOW + timedelta(days=3)).to_pydatetime()
    series = make_resilient(tmp_path, fake_get_factory(fail_eia=True), clock=much_later).get_series("PJM", START, END)
    assert series.source == "simulated"


def test_simulated_provider_is_offline_and_reproducible():
    a = SimulatedProvider().get_series("PJM", START, END)
    b = SimulatedProvider().get_series("PJM", START, END)
    pd.testing.assert_frame_equal(a.data, b.data)
    assert a.source == "simulated"


def test_unknown_region():
    with pytest.raises(ProviderError):
        SimulatedProvider().get_series("MARS", START, END)
