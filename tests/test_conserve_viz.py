from conserve_viz import ElectronState, dot_count, electron_html, flow_seconds, peaker_active, top_fuels
from learning_cards import CARDS, eligible_cards


def _state(level="strained", fraction=1.0, **kw):
    base = dict(demand_mw=150_000, level=level, fraction=fraction, mix_mwh={"NG": 50, "NUC": 30, "WND": 20}, home_kw=2.5, source="live")
    base.update(kw)
    return ElectronState(**base)


def test_more_demand_means_more_dots_and_faster_flow():
    assert dot_count(1.0) > dot_count(0.0)
    assert flow_seconds(1.0) < flow_seconds(0.0)
    assert 0 < flow_seconds(1.0)


def test_peaker_only_when_grid_is_stressed():
    assert not peaker_active("normal") and peaker_active("elevated") and peaker_active("strained")
    assert "Peaker plants: running" in electron_html(_state("strained"))
    assert "Peaker plants: standby" in electron_html(_state("normal", 0.1))


def test_html_has_all_five_stages_and_text_labels():
    html = electron_html(_state())
    for stage in ("Generation", "Transmission", "Substation", "Distribution", "Your home"):
        assert stage in html
    assert "Strained" in html  # state is not conveyed by color alone
    assert "Natural gas 50%" in html and "2.5 kW" in html


def test_reduced_motion_and_mobile_support():
    html = electron_html(_state())
    assert "prefers-reduced-motion: reduce" in html
    assert "max-width:760px" in html and 'name="viewport"' in html


def test_simulated_source_is_disclosed_and_escaped():
    html = electron_html(_state(source="simulated"))
    assert "simulated data" in html
    assert "<script" not in html


def test_missing_mix_does_not_crash():
    assert top_fuels({}) == []
    assert "Fuel mix unavailable" in electron_html(_state(mix_mwh={}))


def test_cards_have_sources_and_follow_state():
    assert all(card.sources or card.id == "shifting-vs-saving" for card in CARDS)
    peak = {c.id for c in eligible_cards("strained", 18, [17, 18, 19, 20])}
    quiet = {c.id for c in eligible_cards("normal", 3, [17, 18, 19, 20])}
    assert "why-evening-expensive" in peak and "what-is-a-peaker" in peak
    assert "why-evening-expensive" not in quiet and "what-is-a-peaker" not in quiet
    assert "transmission-losses" in quiet
