"""Delivered fuel costs: state rows are combined by fuel burned, and EIA's 0 placeholder is never a price."""

import pandas as pd
import pytest
import requests

from demand.fuel_costs import combine_states, fetch_fuel_costs
from demand.types import ProviderError


def row(period, state, fuel, cost, burned):
    return {"period": period, "location": state, "fueltypeid": fuel, "cost-per-btu": cost, "consumption-for-eg-btu": burned}


def test_states_are_weighted_by_fuel_burned():
    rows = [row("2025-01", "PA", "NG", "4.0", "3.0"), row("2025-01", "OH", "NG", "8.0", "1.0")]
    assert combine_states(rows)["NG"].iloc[0] == pytest.approx((4 * 3 + 8 * 1) / 4)


def test_a_zero_cost_is_missing_not_free():
    rows = [row("2025-01", "PA", "NG", "4.0", "3.0"), row("2025-01", "DE", "NG", "0", "5.0")]
    assert combine_states(rows)["NG"].iloc[0] == pytest.approx(4.0)  # DE's withheld 0 does not drag the price down


def test_missing_cost_or_nothing_burned_is_left_out_and_an_empty_month_is_nan():
    rows = [row("2025-01", "PA", "COW", None, "2.0"), row("2025-01", "OH", "COW", "2.5", "0"), row("2025-02", "OH", "COW", "2.5", "1.0")]
    out = combine_states(rows)
    assert pd.isna(out["COL"].iloc[0]) and out["COL"].iloc[1] == pytest.approx(2.5)


def test_columns_use_the_fuel_mix_codes_and_months_are_utc_month_starts():
    out = combine_states([row("2025-03", "PA", "PEL", "20.0", "1.0")])
    assert list(out.columns) == ["NG", "COL", "OIL"] and out.index[0] == pd.Timestamp("2025-03-01", tz="UTC")
    assert out["OIL"].iloc[0] == 20.0 and out[["NG", "COL"]].isna().all(axis=None)


class Resp:
    def __init__(self, body):
        self._body = body

    def raise_for_status(self):
        pass

    def json(self):
        return self._body


def test_fetch_paginates_and_combines():
    pages = [[row("2025-01", "PA", "NG", "4.0", "3.0")], [row("2025-01", "OH", "NG", "8.0", "1.0")]]
    calls = []

    def fake_get(url, params=None, timeout=None):
        calls.append(params["offset"])
        return Resp({"response": {"total": "2", "data": pages[len(calls) - 1]}})

    out = fetch_fuel_costs(api_key="x", get=fake_get)
    assert calls == [0, 1] and out["NG"].iloc[0] == pytest.approx(5.0)


def test_fetch_failure_and_missing_key_are_provider_errors(monkeypatch):
    def boom(url, params=None, timeout=None):
        raise requests.Timeout("slow")

    with pytest.raises(ProviderError):
        fetch_fuel_costs(api_key="x", get=boom)
    monkeypatch.delenv("EIA_API_KEY", raising=False)
    with pytest.raises(ProviderError, match="EIA_API_KEY"):
        fetch_fuel_costs(api_key=None, get=boom)
