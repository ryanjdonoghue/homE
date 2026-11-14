"""The simulator must reproduce the statistics of the history it was fitted on."""

import pandas as pd
import pytest

from demand.simulator import Simulator, load_history
from demand.validate import run


@pytest.fixture(scope="module")
def result() -> dict:
    return run(years=4, seed=7)


def test_mean_demand(result):
    assert result["mean_rel_err"] < 0.02


def test_peak_valley_ratio(result):
    assert result["peak_valley_rel_err"] < 0.03


def test_mean_daily_profile_by_season(result):
    for season, err in result["profile_rmse_relative"].items():
        assert err < 0.05, season


def test_autocorrelation(result):
    h, s = result["historical"]["acf"], result["simulated"]["acf"]
    assert abs(h[1] - s[1]) < 0.02
    assert abs(h[24] - s[24]) < 0.08  # single AR(1) residual slightly under-represents daily memory
    assert abs(h[168] - s[168]) < 0.12


def test_distribution_quantiles(result):
    errs = result["quantile_rel_err"]
    for q in (0.01, 0.1, 0.5, 0.9):
        assert errs[q] < 0.05, q
    assert errs[0.99] < 0.08
    # The extreme tail is a documented weakness; just bound it.
    assert errs[0.999] < 0.15


def test_deterministic_given_seed_and_different_across_seeds():
    sim = Simulator.fit(load_history())
    a = pd.Timestamp("2026-07-01", tz="UTC")
    b = a + pd.Timedelta(days=2)
    one, two, other = sim.simulate(a, b, seed=1), sim.simulate(a, b, seed=1), sim.simulate(a, b, seed=2)
    pd.testing.assert_frame_equal(one, two)
    assert not one["demand_mw"].equals(other["demand_mw"])
    assert len(one) == 48 and one.index[0] == a


def test_summer_evening_peak_exceeds_overnight_valley():
    sim = Simulator.fit(load_history())
    out = sim.simulate(pd.Timestamp("2026-07-06", tz="UTC"), pd.Timestamp("2026-07-13", tz="UTC"), seed=3)
    local = out.tz_convert("America/New_York")
    by_hour = local["demand_mw"].groupby(local.index.hour).mean()
    assert by_hour.loc[15:20].max() > 1.2 * by_hour.loc[2:5].min()
