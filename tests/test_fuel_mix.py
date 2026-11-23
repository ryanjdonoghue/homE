import pytest

from ui.fuel_mix import OTHER_KEY, summarize_mix


def test_small_and_negative_sources_fold_into_one_other_entry():
    mix = {"NG": 400.0, "WND": 300.0, "NUC": 200.0, "SUN": 5.0, "GEO": 3.0, "UES": -13.0, "OES": 0.0}
    items = summarize_mix(mix)
    assert [i.key for i in items] == ["NG", "WND", "NUC", OTHER_KEY]
    other = items[-1]
    assert other.mwh == pytest.approx(8.0) and other.label == "2 smaller sources"


def test_shares_cover_positive_generation_only_and_sum_to_one():
    items = summarize_mix({"NG": 60.0, "COL": 40.0, "UES": -50.0})
    assert sum(i.share for i in items) == pytest.approx(1.0)
    assert items[0].share == pytest.approx(0.6)


def test_new_eia_storage_codes_get_readable_names():
    labels = {i.key: i.label for i in summarize_mix({"SNB": 50.0, "WNB": 50.0, "NG": 100.0}, min_share=0.0)}
    assert labels["SNB"] == "Solar + battery" and labels["WNB"] == "Wind + battery"


def test_empty_or_all_nonpositive_mix_is_empty():
    assert summarize_mix({}) == [] and summarize_mix({"NG": 0.0, "UES": -3.0}) == []
