"""Loading a manual PJM price export and scoring the model against it."""

import numpy as np
import pandas as pd
import pytest

from forecast.evaluate_price_model import compare, load_lmp


def write_export(folder, name, hours, price_col="total_lmp_rt", nodes=("PJM-RTO",), start="2025-03-01"):
    stamps = pd.date_range(start, periods=hours, freq="h", tz="UTC")
    rows = []
    for node in nodes:
        for i, t in enumerate(stamps):
            rows.append({"datetime_beginning_utc": t.strftime("%m/%d/%Y %I:%M:%S %p"), "pnode_name": node, price_col: 30 + i % 24 + (100 if node != "PJM-RTO" else 0)})
    pd.DataFrame(rows).to_csv(folder / name, index=False)
    return stamps


def test_no_folder_or_no_files_means_no_published_prices(tmp_path):
    assert load_lmp(tmp_path / "missing") is None and load_lmp(tmp_path) is None


def test_system_node_is_picked_and_files_are_merged_without_duplicates(tmp_path):
    write_export(tmp_path, "a.csv", 48, nodes=("PJM-RTO", "WESTERN HUB"))
    write_export(tmp_path, "b.csv", 48, nodes=("PJM-RTO",), start="2025-03-02")  # overlaps the second day of a.csv
    series = load_lmp(tmp_path)
    assert len(series) == 72 and series.index.is_unique and series.index.tz is not None
    assert series.max() < 100  # the 100+ values are WESTERN HUB's, not the system price


def test_day_ahead_column_is_accepted_and_a_bad_file_says_what_is_missing(tmp_path):
    write_export(tmp_path, "a.csv", 24, price_col="total_lmp_da")
    assert len(load_lmp(tmp_path)) == 24
    pd.DataFrame({"x": [1]}).to_csv(tmp_path / "bad.csv", index=False)
    with pytest.raises(ValueError, match="need columns"):
        load_lmp(tmp_path)


def test_compare_scores_a_perfect_match_and_a_scaled_one():
    idx = pd.date_range("2025-03-01", periods=24 * 5, freq="h", tz="UTC")
    model = pd.Series(25 + 10 * np.sin(np.arange(len(idx)) / 24 * 2 * np.pi), index=idx)
    same = compare(model, model.copy())
    assert same["corr_level"] == pytest.approx(1.0) and same["corr_shape"] == pytest.approx(1.0)
    assert same["slope_published_per_model"] == pytest.approx(1.0) and same["bias_usd_per_mwh"] == pytest.approx(0.0)
    doubled = compare(model, model * 2)
    assert doubled["slope_published_per_model"] == pytest.approx(2.0) and doubled["corr_level"] == pytest.approx(1.0)


def test_compare_refuses_too_little_overlap():
    idx = pd.date_range("2025-03-01", periods=10, freq="h", tz="UTC")
    with pytest.raises(ValueError, match="export more months"):
        compare(pd.Series(1.0, index=idx), pd.Series(1.0, index=idx))
