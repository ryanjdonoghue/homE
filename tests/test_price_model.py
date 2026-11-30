"""The fuel-cost price model: shares of the next MW by demand band, times cost per MWh."""

import numpy as np
import pandas as pd
import pytest

from forecast.fuel_mix import FUELS
from forecast.price_model import MMBTU_PER_MWH, FuelCostPrice

INDEX = pd.date_range("2025-01-01", periods=24 * 120, freq="h", tz="UTC")


def synthetic():
    """Gas always takes 70% of a change in demand; coal takes the other 30% below 100 GW, petroleum above it."""
    rng = np.random.default_rng(1)
    demand = pd.Series(100_000 + np.cumsum(rng.normal(0, 700, len(INDEX))), index=INDEX)
    demand = demand.clip(80_000, 120_000)
    mix = pd.DataFrame(0.0, index=INDEX, columns=list(FUELS))
    high = demand > 100_000
    mix["NG"] = 0.7 * demand
    mix["COL"] = (0.3 * demand).where(~high, 30_000.0)
    mix["OIL"] = (0.3 * demand).where(high, 0.0)
    return demand, mix


COSTS = pd.DataFrame(
    {"NG": [3.0, 4.0], "COL": [2.0, 2.0], "OIL": [20.0, 20.0]},
    index=pd.DatetimeIndex([pd.Timestamp("2025-01-01", tz="UTC"), pd.Timestamp("2025-02-01", tz="UTC")]),
)


def test_shares_sum_to_at_most_one_and_oil_appears_only_at_high_demand():
    demand, mix = synthetic()
    shares = FuelCostPrice().fit(demand, mix).shares
    assert (shares.sum(axis=1) <= 1 + 1e-9).all() and (shares >= 0).all().all()
    assert shares["OIL"].iloc[-1] > shares["OIL"].iloc[0]  # the top band leans on petroleum more than the bottom one


def test_price_is_share_times_fuel_cost_times_heat_rate():
    demand, mix = synthetic()
    model = FuelCostPrice().fit(demand, mix)
    band = 2
    hour = pd.Series([(model.edges[band] + model.edges[band + 1]) / 2], index=demand.index[[100]])  # a band's centre
    month = hour.index[0].month
    expected = sum(
        model.shares.loc[band, f] * COSTS.loc[pd.Timestamp(2025, month, 1, tz="UTC"), f] * MMBTU_PER_MWH[f]
        for f in ("NG", "COL", "OIL")
    )
    assert model.price_usd_per_mwh(hour, COSTS).iloc[0] == pytest.approx(expected)


def test_price_moves_smoothly_between_two_band_centres():
    demand, mix = synthetic()
    model = FuelCostPrice().fit(demand, mix)
    idx = pd.date_range("2025-01-01", periods=3, freq="h", tz="UTC")
    centres = (model.edges[:-1] + model.edges[1:]) / 2
    ends = model.price_usd_per_mwh(pd.Series([centres[1], centres[2], centres[1]], index=idx), COSTS)
    middle = model.price_usd_per_mwh(pd.Series([(centres[1] + centres[2]) / 2], index=idx[:1]), COSTS).iloc[0]
    assert middle == pytest.approx((ends.iloc[0] + ends.iloc[1]) / 2)


def test_heat_rates_are_the_cited_values_in_mmbtu_per_mwh():
    assert MMBTU_PER_MWH == pytest.approx({"NG": 7.781, "COL": 10.647, "OIL": 10.969})


def test_costlier_gas_raises_the_price_and_a_newer_month_reuses_the_last_published_one():
    demand, mix = synthetic()
    model = FuelCostPrice().fit(demand, mix)
    jan = demand[demand.index.month == 1].iloc[:50]
    feb = demand[demand.index.month == 2].iloc[:50]
    assert model.price_usd_per_mwh(feb, COSTS).mean() != model.price_usd_per_mwh(jan, COSTS).mean()
    april = demand[demand.index.month == 4].iloc[:24]  # beyond the last published month (February)
    flat = pd.DataFrame(COSTS.iloc[-1].to_dict(), index=pd.DatetimeIndex([pd.Timestamp("2025-04-01", tz="UTC")]))
    assert model.price_usd_per_mwh(april, COSTS).to_numpy() == pytest.approx(model.price_usd_per_mwh(april, flat).to_numpy())


def test_missing_demand_gives_a_missing_price():
    demand, mix = synthetic()
    model = FuelCostPrice().fit(demand, mix)
    probe = demand.iloc[:3].copy()
    probe.iloc[1] = np.nan
    out = model.price_usd_per_mwh(probe, COSTS)
    assert out.isna().tolist() == [False, True, False]


def test_on_real_history_price_rises_with_demand_and_lands_in_a_plausible_range():
    from demand.history import load_history
    from forecast.evaluate_fuel_mix import load_fuel_mix

    h = load_history()
    mix = load_fuel_mix().reindex(h.index)
    costs = pd.read_csv("demand/history/pjm_fuel_costs.csv", index_col=0, parse_dates=True)
    train = h.index < pd.Timestamp("2024-01-01", tz="UTC")
    model = FuelCostPrice().fit(h["demand_mw"][train], mix[train])
    test = h.loc[h.index >= pd.Timestamp("2025-01-01", tz="UTC"), "demand_mw"].dropna()
    price = model.price_usd_per_mwh(test, costs)
    by_band = price.groupby(model._band(test)).mean()
    assert by_band.iloc[-1] > by_band.iloc[0]  # the busiest hours cost more than the quietest
    assert 15 < price.mean() < 60  # fuel cost of energy in $/MWh, not a market price
