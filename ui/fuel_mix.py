"""The fuel-mix display: one stacked bar plus a compact legend, instead of a line per EIA code."""

from dataclasses import dataclass

import altair as alt
import streamlit as st

from core.grid_data import FUEL_TYPE_NAMES
from ui import components
from ui.conserve_viz import FUEL_COLORS
from ui.theme import PLAN

OTHER_KEY = "_other"
OTHER_COLOR = "#B8B29E"
# Colors for the codes conserve_viz doesn't cover (Okabe-Ito family, readable next to its neighbors).
EXTRA_COLORS = {"BAT": "#8C6BB1", "PS": "#4D8FAC", "SNB": "#C9B100", "WNB": "#7FB8DA", "OES": "#9A9A9A", "UES": "#9A9A9A"}


@dataclass(frozen=True)
class MixItem:
    key: str  # EIA fuel code, or OTHER_KEY for the grouped remainder
    label: str
    share: float  # 0..1 of positive generation
    mwh: float
    color: str


def summarize_mix(mix: dict[str, float], min_share: float = 0.01) -> list[MixItem]:
    """Largest sources first; anything under `min_share` (and any negative reading) is folded into one
    'Other sources' entry so the display stays short. Shares are of positive generation only."""
    positive = {code: mwh for code, mwh in mix.items() if mwh > 0}
    total = sum(positive.values())
    if total <= 0:
        return []
    items, other_mwh, other_n = [], 0.0, 0
    for code, mwh in sorted(positive.items(), key=lambda kv: kv[1], reverse=True):
        if mwh / total < min_share:
            other_mwh += mwh
            other_n += 1
            continue
        color = FUEL_COLORS.get(code) or EXTRA_COLORS.get(code, OTHER_COLOR)
        items.append(MixItem(code, FUEL_TYPE_NAMES.get(code, code), mwh / total, mwh, color))
    if other_n:
        label = "1 smaller source" if other_n == 1 else f"{other_n} smaller sources"
        items.append(MixItem(OTHER_KEY, label, other_mwh / total, other_mwh, OTHER_COLOR))
    return items


def fuel_mix_chart(mix: dict[str, float]) -> None:
    """A single 100%-stacked bar (order = size, so left-to-right reads as biggest-to-smallest) and a legend."""
    items = summarize_mix(mix)
    if not items:
        st.info("Fuel mix unavailable.")
        return
    rows = [
        {"label": i.label, "share": i.share, "mwh": i.mwh, "order": n} for n, i in enumerate(items)
    ]
    chart = (
        alt.Chart(alt.Data(values=rows))
        .mark_bar(stroke=PLAN.ink, strokeWidth=1, height=36)
        .encode(
            x=alt.X("share:Q", stack="zero", axis=None, scale=alt.Scale(domain=[0, 1])),
            order=alt.Order("order:Q"),
            color=alt.Color(
                "label:N", legend=None, scale=alt.Scale(domain=[i.label for i in items], range=[i.color for i in items])
            ),
            tooltip=[
                alt.Tooltip("label:N", title="Source"),
                alt.Tooltip("share:Q", title="Share", format=".1%"),
                alt.Tooltip("mwh:Q", title="MWh", format=",.0f"),
            ],
        )
        .properties(height=48)
    )
    st.altair_chart(chart, width="stretch")
    components.fuel_legend([(i.label, i.share, i.color) for i in items])
