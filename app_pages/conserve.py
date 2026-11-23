"""Conserve page: follow the electron from the power plant down to the home, stage by stage."""

import streamlit as st

from ui.components import block, stage, status_pill
from ui.conserve_viz import DISTRIBUTION_TEXT, LEVEL_LABELS, SUBSTATION_TEXT, TRANSMISSION_TEXT, peaker_active
from demand.types import REGIONS
from ui.fuel_mix import fuel_mix_chart
from ui.learning_cards import eligible_cards
from core.load_model import baseline_household
from ui.ui_common import (
    cached_grid_mix,
    cached_grid_state,
    source_badge,
    house_walk,
    stress_chart,
)

STRESS_WINDOW_HOURS = 12  # the chart shows this many hours before and after now (24 total)

st.title("Follow the electron")
st.write("See how electricity gets from a power plant to your home, how busy the grid is right now, and why it matters.")

state = cached_grid_state()
if state is None:
    st.error("Grid demand isn't available right now (live EIA data couldn't be loaded). Check EIA_API_KEY and your connection.")
    st.stop()

source_badge(state)
tz = REGIONS[state.region].timezone
house = baseline_household()

# ---- 1. Power plant -----------------------------------------------------------------------
with stage(1, 5, "Power plant", eyebrow="United States", key="plant"):
    try:  # same U.S. fuel mix the planner page shows, so the percentages agree
        mix_result = cached_grid_mix()
        st.caption(
            f"Scope: **United States (lower 48).** Generation shares are the national fuel mix (EIA period "
            f"{mix_result['period']}), as on the Plan page. Next we zoom in to the region your home is in."
        )
        fuel_mix_chart(mix_result["mix"])
    except RuntimeError:
        st.info("Fuel mix unavailable.")
    running = peaker_active(state.level)
    status_pill(f"Peaker plants ({state.region} region): {'running' if running else 'standby'}", running)

# ---- 2. Transmission ----------------------------------------------------------------------
with stage(2, 5, "Transmission", eyebrow=f"{state.region} region", key="transmission"):
    st.write(TRANSMISSION_TEXT)
    with block("transmission-busy", "How busy is the grid?"):
        st.caption(
            f"Scope: **{REGIONS[state.region].name}.** Demand and stress below are for this region, not the whole U.S. "
            "The 24 hours around now: 12 behind us, 12 ahead."
        )
        cols = st.columns(3)
        cols[0].metric("Demand now", f"{state.current_mw / 1000:,.1f} GW")
        cols[1].metric("Grid stress", LEVEL_LABELS[state.level])
        window_forecast = state.forecast.to_frame().iloc[:STRESS_WINDOW_HOURS]["point"]
        peak_row = window_forecast.idxmax()
        cols[2].metric(
            f"Forecast peak (next {STRESS_WINDOW_HOURS} h)",
            f"{window_forecast.max() / 1000:,.1f} GW",
            help=f"At {peak_row.tz_convert(tz).strftime('%a %-I %p')} local time",
        )
        stress_chart(state, hours_each_side=STRESS_WINDOW_HOURS)

    # Learning card (skippable): about grid stress and peak hours, so it sits beside that data.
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
                st.caption(
                    "Sources: " + " · ".join(f"[{label}]({url})" for label, url in card.sources)
                    if card.sources
                    else "Sources: this app's own model."
                )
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

# ---- 3. Substation ------------------------------------------------------------------------
with stage(3, 5, "Substation", eyebrow="Local", key="substation"):
    st.write(SUBSTATION_TEXT)

# ---- 4. Distribution ----------------------------------------------------------------------
with stage(4, 5, "Distribution", eyebrow="Local", key="distribution"):
    st.write(DISTRIBUTION_TEXT)

# ---- 5. Your home -------------------------------------------------------------------------
with stage(5, 5, "Your home", eyebrow="At home", key="home"):
    # Only the assets this app models and lets you shift, so this is a list of contributors, not a household total.
    contributors = sorted(
        ((change.name, change.asset_curve(house)[state.local_hour]) for _, change in house_walk()),
        key=lambda item: item[1],
        reverse=True,
    )
    with block("home-contributors", "Significant contributors right now"):
        st.caption(
            "The things in a home that you can move to a better time, and what each is drawing at this hour. "
            "These are modeled typical schedules, not meter readings, and they aren't your whole home."
        )
        for column, (name, kw) in zip(st.columns(len(contributors)), contributors):
            column.metric(name, f"{kw:.1f} kW")
        if all(kw < 0.05 for _, kw in contributors):
            st.caption("None of the three is drawing much at this hour, which is part of why they can be moved.")
    st.page_link("app_pages/planner.py", label="Plan when your home uses power")
