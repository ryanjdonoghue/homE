"""Short, skippable learning cards tied to what the grid is doing right now.

Every factual claim is tied to a source that was checked on 2026-11-03 (see `sources`).
Where the app's own numbers are illustrative, the card says so.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Card:
    id: str
    title: str
    body: str
    sources: tuple[tuple[str, str], ...] = field(default_factory=tuple)  # (label, url)
    # Show when the grid is in one of these states (None = always eligible).
    levels: tuple[str, ...] | None = None
    peak_hours_only: bool = False


CARDS: tuple[Card, ...] = (
    Card(
        id="why-evening-expensive",
        title="Why is the evening expensive?",
        body=(
            "When many people use power at once, the grid has to call on every available plant, "
            "including expensive ones that sit idle most of the year. In this app, the price curve "
            "is derived from forecast demand: busier hours lean on costlier fuels and get higher "
            "prices. The dollar amounts come from a fuel-cost model scaled to one published time-of-use tariff (BGE, Maryland), not your own utility's rates."
        ),
        sources=(
            ("EIA: Electric generators' roles vary due to daily and seasonal variation in demand",
             "https://www.eia.gov/todayinenergy/detail.php?id=1710"),
        ),
        levels=("elevated", "strained"),
        peak_hours_only=True,
    ),
    Card(
        id="what-is-a-peaker",
        title="What is a peaker plant?",
        body=(
            "A peaker plant is a generator that runs only when demand is highest. Many are natural "
            "gas combustion turbines: they cost more to operate than other plant types, but they "
            "can start quickly, so grid operators use them for short demand spikes. Less demand at "
            "the peak means they run less."
        ),
        sources=(
            ("EIA: Natural gas-fired combustion turbines are generally used to meet peak electricity load",
             "https://www.eia.gov/todayinenergy/detail.php?id=13191"),
            ("EIA: Electric generators' roles vary due to daily and seasonal variation in demand",
             "https://www.eia.gov/todayinenergy/detail.php?id=1710"),
        ),
        levels=("elevated", "strained"),
    ),
    Card(
        id="transmission-losses",
        title="Why do transmission losses matter?",
        body=(
            "Some electricity is lost as heat in wires and transformers on the way to you: about 5% "
            "of the electricity moved through the U.S. grid, averaged over 2018-2022. Resistive "
            "heating grows with the square of the current, so lines lose proportionally more when "
            "they carry heavy loads. That is one reason a kWh used at peak costs the system more "
            "than a kWh used overnight (the 'square of the current' point is basic physics, not "
            "from the EIA page)."
        ),
        sources=(
            ("EIA FAQ: How much electricity is lost in transmission and distribution in the United States?",
             "https://www.eia.gov/tools/faqs/faq.php?id=105&t=3"),
        ),
    ),
    Card(
        id="plan-for-the-peak",
        title="Why does the grid plan for the peak?",
        body=(
            "PJM, the grid operator for New Jersey and 12 other states plus D.C., buys capacity ahead "
            "of time based on forecast peak load, so there is enough supply on the highest-demand "
            "days. The peak, not the average, is what drives how much capacity has to exist, which "
            "is why shaving it matters. Demand response programs pay participants to cut use when "
            "demand is high."
        ),
        sources=(
            ("PJM: Capacity Market (RPM)", "https://www.pjm.com/markets-and-operations/rpm.aspx"),
            ("PJM: Demand Response", "https://www.pjm.com/markets-and-operations/demand-response.aspx"),
        ),
        levels=("normal", "elevated", "strained"),
    ),
    Card(
        id="shifting-vs-saving",
        title="Shifting is not the same as saving",
        body=(
            "Moving an EV charge or a water heater to a quieter hour doesn't reduce the kWh you use. "
            "It lowers your load at the busiest hours, which can reduce strain, and it can change "
            "your cost and the carbon intensity of the power you use. Using less overall is a "
            "separate, additional way to help."
        ),
    ),
)


def eligible_cards(level: str, local_hour: int, peak_hours: list[int]) -> list[Card]:
    """Cards relevant right now, most situational first, then the always-on ones."""
    in_peak = local_hour in peak_hours
    situational, general = [], []
    for card in CARDS:
        if card.levels is not None and level not in card.levels:
            continue
        if card.peak_hours_only and not in_peak:
            continue
        (situational if (card.levels is not None) else general).append(card)
    return situational + general
