"""EIA fuel-mix hours are UTC; the app's hour-of-day curves must be local."""

import pytest
import requests

from core import grid_data
from core.grid_data import mix_by_local_hour

NY = "America/New_York"


def test_utc_period_is_shifted_to_local_hour_in_winter_and_summer():
    # 18:00 UTC is 1 pm EST in winter (UTC-5) and 2 pm EDT in summer (UTC-4).
    assert list(mix_by_local_hour({"2026-01-15T18": {"SUN": 1.0}}, NY)) == [13]
    assert list(mix_by_local_hour({"2026-07-15T18": {"SUN": 1.0}}, NY)) == [14]


def test_midnight_utc_wraps_to_the_previous_evening():
    assert list(mix_by_local_hour({"2026-01-15T02": {"NG": 1.0}}, NY)) == [21]


def test_a_full_day_covers_all_24_local_hours():
    periods = {f"2026-11-27T{h:02d}": {"NG": 1.0} for h in range(24)}
    assert sorted(mix_by_local_hour(periods, NY)) == list(range(24))


def test_solar_peaks_around_local_noon_not_utc_noon():
    # Midday solar on the grid follows the sun: a peak at 17-19 UTC lands at 12-14 local in winter.
    solar = {17: 77120, 18: 81117, 19: 79979}
    periods = {f"2026-11-27T{h:02d}": {"SUN": v} for h, v in solar.items()}
    local = mix_by_local_hour(periods, NY)
    assert max(local, key=lambda hour: local[hour]["SUN"]) == 13


def test_cache_fallback_is_converted_to_local_time_on_read(tmp_path, monkeypatch):
    monkeypatch.setattr(grid_data, "CACHE_PATH", tmp_path / "cache.json")
    monkeypatch.setattr(grid_data, "_fetch_rows", lambda *a, **k: [
        {"period": "2026-01-15T18", "fueltype": "SUN", "value": "5"},
    ])
    assert list(grid_data.get_hourly_grid_mix("US48")["by_hour"]) == [13]  # live
    monkeypatch.setattr(grid_data, "_fetch_rows", lambda *a, **k: (_ for _ in ()).throw(requests.ConnectionError("down")))
    assert list(grid_data.get_hourly_grid_mix("US48")["by_hour"]) == [13]  # cached copy, same local hour


def test_no_cache_and_no_live_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(grid_data, "CACHE_PATH", tmp_path / "cache.json")
    monkeypatch.setattr(grid_data, "_fetch_rows", lambda *a, **k: (_ for _ in ()).throw(requests.ConnectionError("down")))
    with pytest.raises(RuntimeError):
        grid_data.get_hourly_grid_mix("US48")
