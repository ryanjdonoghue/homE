from ui.conserve_viz import peaker_active
from ui.learning_cards import CARDS, eligible_cards


def test_peaker_only_when_grid_is_stressed():
    assert not peaker_active("normal") and peaker_active("elevated") and peaker_active("strained")


def test_cards_have_sources_and_follow_state():
    assert all(card.sources or card.id == "shifting-vs-saving" for card in CARDS)
    peak = {c.id for c in eligible_cards("strained", 18, [17, 18, 19, 20])}
    quiet = {c.id for c in eligible_cards("normal", 3, [17, 18, 19, 20])}
    assert "why-evening-expensive" in peak and "what-is-a-peaker" in peak
    assert "why-evening-expensive" not in quiet and "what-is-a-peaker" not in quiet
    assert "transmission-losses" in quiet
