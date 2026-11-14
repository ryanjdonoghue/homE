"""Conserve page: follow the electron, watch grid stress, and learn why."""

import streamlit as st

from conserve_viz import ElectronState, LEVEL_LABELS, electron_html
from demand.types import REGIONS
from learning_cards import eligible_cards
from load_model import baseline_household
from ui_common import (
    cached_grid_mix,
    cached_grid_state,
    render_html,
    source_badge,
    stress_chart,
)

STRESS_WINDOW_HOURS = 12  # the chart shows this many hours before and after now (24 total)

st.title("Follow the electron")
st.write("See how electricity gets from a power plant to your home, how busy the grid is right now, and why it matters.")

state = cached_grid_state()
if state is None:
    st.error("Grid demand isn't available right now (neither live data nor the simulator could load).")
    st.stop()

source_badge(state)
tz = REGIONS[state.region].timezone
house = baseline_household()

# ---- 1. The journey -----------------------------------------------------------------------
st.subheader("From power plant to plug")
try:  # same U.S. fuel mix the planner page shows, so the percentages agree
    mix_result = cached_grid_mix()
    mix = mix_result["mix"]
    st.caption(f"Generation shares are the current U.S. grid mix (EIA period {mix_result['period']}), as on the Plan page.")
except RuntimeError:
    mix = {}
render_html(
    electron_html(
        ElectronState(
            demand_mw=state.current_mw,
            level=state.level,
            fraction=state.fraction,
            mix_mwh=mix,
            home_kw=house.hourly_load_kw()[state.local_hour],
            source=state.source,
        )
    ),
    height=620,
)

# ---- 2. Grid stress -----------------------------------------------------------------------
st.subheader("How busy is the grid?")
st.caption("The 24 hours around now: 12 behind us, 12 ahead.")
cols = st.columns(3)
cols[0].metric("Demand now", f"{state.current_mw / 1000:,.1f} GW")
cols[1].metric("Grid stress", LEVEL_LABELS[state.level])
window_forecast = state.forecast.to_frame().iloc[:STRESS_WINDOW_HOURS]["point"]
peak_row = window_forecast.idxmax()
cols[2].metric(f"Forecast peak (next {STRESS_WINDOW_HOURS} h)", f"{window_forecast.max() / 1000:,.1f} GW",
               help=f"At {peak_row.tz_convert(tz).strftime('%a %-I %p')} local time")
stress_chart(state, hours_each_side=STRESS_WINDOW_HOURS)

# ---- 3. Learning cards (skippable) -------------------------------------------------------
cards = eligible_cards(state.level, state.local_hour, state.peak_hours)
if cards:
    if "card_index" not in st.session_state:
        st.session_state.card_index = 0
    if "cards_hidden" not in st.session_state:
        st.session_state.cards_hidden = False
    if not st.session_state.cards_hidden:
        card = cards[st.session_state.card_index % len(cards)]
        with st.container(border=True):
            st.markdown(f"##### {card.title}")
            st.write(card.body)
            st.caption("Sources: " + " · ".join(f"[{label}]({url})" for label, url in card.sources) if card.sources else "Sources: this app's own model.")
            left, right = st.columns(2)
            if left.button("Next card", key="card-next"):
                st.session_state.card_index += 1
                st.rerun()
            if right.button("Skip learning cards", key="card-hide"):
                st.session_state.cards_hidden = True
                st.rerun()
    elif st.button("Show learning cards again", key="card-show"):
        st.session_state.cards_hidden = False
        st.rerun()
