"""Planner page: walk through the house (driveway, living spaces, utility room), reschedule each asset,
then see the whole-house impact."""

import pandas as pd
import streamlit as st

from ui.analogies import analogize
from ui.components import block, section, section_header
from ui.content import CHEAPEST_NUDGE, KW_VS_KWH, OPTIMIZE_HELP, SCALE_NOTE, SCHEDULE_WHY
from demand.types import REGIONS
from core.impact import RATE_USD_PER_KWH, environmental_impact, financial_impact, hourly_carbon_intensity
from core.load_model import baseline_household
from ui.fuel_mix import fuel_mix_chart
from ui.narrate import narrate_change
from core.optimize import optimization_options
from ui.ui_common import (
    apply_windows,
    carbon_curve_for,
    cached_grid_mix,
    cached_grid_state,
    cached_hourly_grid_mix,
    format_hour_ampm,
    format_hour_range,
    format_windows,
    house_walk,
    impact_metric,
    load_curve_chart,
    source_badge,
)
from ui.units import ENERGY_UNITS, POWER_UNITS, WORKED_EXAMPLE


def asset_section(step: int, room: str, change, baseline, rates, carbon_curve, grid_error):
    """One stop on the walk: describe the asset, optimize it, fine-tune it, show its impact.

    Returns the chosen windows so the whole-house summary can combine the stops.
    """
    slug = change.name.lower().replace(" ", "-")
    with section(slug):
        section_header(change.name, eyebrow=room, step=step)
        st.caption(change.description)

        options = []
        if carbon_curve is not None:
            options = optimization_options(baseline, change, carbon_curve, rates)
            avg_intensity = sum(carbon_curve) / len(carbon_curve)
            avg_rate = sum(rates) / len(rates)

            with block(f"{slug}-optimize", "Let the app find the best schedule", OPTIMIZE_HELP):
                option_cols = st.columns(len(options))
                for column, option in zip(option_cols, options):
                    with column, st.container(border=True, key=f"option-{slug}-{option.goal.lower()}"):
                        st.markdown(f"##### {option.goal}")
                        st.caption(format_windows(change, option.windows))
                        impact_metric(st, "Daily cost saved", "Daily cost increase", option.money["savings_usd"], "$")
                        impact_metric(st, "Daily CO2 avoided", "Daily CO2 increase", option.co2["co2_reduction_lb"], "lb")
                        for line in analogize(
                            option.co2["co2_reduction_lb"], option.money["savings_usd"], avg_intensity, avg_rate
                        ):
                            st.caption(line)
                        st.button(
                            "Apply this schedule",
                            key=f"apply-{change.name}-{option.goal}",
                            on_click=apply_windows,
                            args=(change, option.windows),
                        )
        else:
            st.info("Grid data isn't available, so the optimizer is disabled.")

        windows = []
        with block(f"{slug}-tune", "Or fine-tune it yourself"):
            for segment in change.segments:
                st.markdown(f"**{segment.label}**: naive schedule {format_hour_range(segment.naive_hours)}")
                seg_col1, seg_col2 = st.columns(2)
                start_key = f"{change.name}-{segment.label}-start"
                duration_key = f"{change.name}-{segment.label}-duration"
                # Keep the window inside the segment's period (morning stays before noon, evening after).
                start_options = segment.start_hours(1)
                if st.session_state.get(start_key, segment.default_start_hour) not in start_options:
                    st.session_state[start_key] = segment.default_start_hour
                start_hour = seg_col1.select_slider(
                    f"{segment.label}: new start time",
                    options=start_options,
                    value=segment.default_start_hour,
                    format_func=format_hour_ampm,
                    key=start_key,
                )
                max_duration = segment.max_duration(start_hour)
                if st.session_state.get(duration_key, segment.default_duration) > max_duration:
                    st.session_state[duration_key] = max_duration
                if max_duration > 1:
                    duration = seg_col2.slider(
                        f"{segment.label}: new duration (hours)",
                        min_value=1,
                        max_value=max_duration,
                        value=min(segment.default_duration, max_duration),
                        key=duration_key,
                    )
                else:
                    duration = 1
                    seg_col2.caption("Duration: 1 hour (the latest start leaves room for only one)")
                windows.append((start_hour, duration))

            modified = change.apply(baseline, windows)
            asset_baseline = change.asset_curve(baseline)
            asset_modified = change.asset_curve(modified)
            load_curve_chart(asset_baseline, asset_modified, y_title=f"{change.name} load (kW)")

        with block(f"{slug}-impact", "Impact"):
            if carbon_curve is None:
                st.error(grid_error)
                return windows

            money = financial_impact(asset_baseline, asset_modified, rates)
            co2 = environmental_impact(asset_baseline, asset_modified, carbon_curve)
            col1, col2, col3 = st.columns([1, 1, 2])
            col1.metric(
                f"{change.name} daily cost",
                f"${money['modified_cost_usd']:.2f}",
                f"{-money['savings_usd']:+.2f}",
                delta_color="inverse",
            )
            col2.metric(
                f"{change.name} daily CO2",
                f"{co2['modified_co2_lb']:.2f} lb",
                f"{-co2['co2_reduction_lb']:+.2f} lb",
                delta_color="inverse",
            )
            with col3:
                for line in analogize(co2["co2_reduction_lb"], money["savings_usd"], avg_intensity, avg_rate):
                    st.write(line)

            # Counter-nudge: if the user chose the cheapest schedule, show what that gave up.
            by_goal = {option.goal: option for option in options}
            cheapest, cleanest = by_goal["Cheapest"], by_goal["Cleanest"]
            extra_co2 = cleanest.co2["co2_reduction_lb"] - co2["co2_reduction_lb"]
            if windows == cheapest.windows and cheapest.windows != cleanest.windows and extra_co2 > 0.01:
                extra_cost = money["savings_usd"] - cleanest.money["savings_usd"]
                st.warning(
                    f"{CHEAPEST_NUDGE}\n\nThe cleanest schedule would avoid **{extra_co2:.1f} lb more CO2** per day "
                    f"and cost **${extra_cost:.2f} more**. "
                    + " ".join(analogize(extra_co2, 0.0, avg_intensity, avg_rate))
                )
    return windows


# ---- Page ----------------------------------------------------------------------------------

st.title("Flipping the Switch")
st.write("Walk through the house from the driveway to the utility room, and choose when each asset uses power.")
st.caption(SCHEDULE_WHY)

# Fetch everything the sections need up front, so each section below is pure layout.
grid_state = cached_grid_state()
rates = grid_state.rates if grid_state is not None else RATE_USD_PER_KWH
baseline = baseline_household()

grid_result = None
grid_mix_error = None
try:
    grid_result = cached_grid_mix()
except RuntimeError as exc:
    grid_mix_error = str(exc)

carbon_curve = None
grid_error = None
try:
    carbon_curve = hourly_carbon_intensity(cached_hourly_grid_mix()["by_hour"])
except RuntimeError as exc:
    grid_error = str(exc)
    if grid_state is not None:  # keep the optimizer usable offline, with a clearly labeled stand-in
        carbon_curve, _ = carbon_curve_for(grid_state)
        st.warning("Grid fuel-mix data is unavailable, so CO2 figures use an illustrative curve that rises with demand.")

# ---- Outside: the grid ---------------------------------------------------------------------
with section("grid"):
    section_header("Outside: the grid", eyebrow="United States")
    if grid_result is not None:
        st.caption(
            f"Scope: **United States (lower 48).** This fuel mix covers the whole national grid, not one region. "
            f"Period: {grid_result['period']}"
        )
        fuel_mix_chart(grid_result["mix"])
    else:
        st.error(grid_mix_error)

    # Price curve shaped by forecast grid demand; the fixed illustrative table is the fallback.
    if grid_state is not None:
        source_badge(grid_state)
        st.caption(
            f"From here on, demand and prices are for the **{REGIONS[grid_state.region].name}** region, not the U.S. total. "
            "Prices are illustrative, but the expensive hours follow today's forecast demand there."
        )

# ---- The walk: driveway -> living spaces -> utility room -----------------------------------
house = baseline
changes = []
for step, (room, change) in enumerate(house_walk(), start=1):
    windows = asset_section(step, room, change, baseline, rates, carbon_curve, grid_error)
    # Each change only touches its own appliance, so the stops combine into one whole-house schedule.
    house = change.apply(house, windows)
    changes.append(change)

# ---- Whole house ---------------------------------------------------------------------------
money = co2 = None
analogy_lines = []
with section("whole-house"):
    section_header("Whole house", eyebrow="Your results")

    with block("whole-house-schedule", "All three schedules together"):
        load_curve_chart(baseline.hourly_load_kw(), house.hourly_load_kw())

    with block("whole-house-impact", "Total impact"):
        if carbon_curve is None:
            st.error(grid_error)
        else:
            avg_intensity = sum(carbon_curve) / len(carbon_curve)
            avg_rate = sum(rates) / len(rates)
            money = financial_impact(baseline.hourly_load_kw(), house.hourly_load_kw(), rates)
            co2 = environmental_impact(baseline.hourly_load_kw(), house.hourly_load_kw(), carbon_curve)
            col1, col2 = st.columns(2)
            col1.metric(
                "Whole-house daily cost",
                f"${money['modified_cost_usd']:.2f}",
                f"{-money['savings_usd']:+.2f}",
                delta_color="inverse",
            )
            col2.metric(
                "Whole-house daily CO2",
                f"{co2['modified_co2_lb']:.2f} lb",
                f"{-co2['co2_reduction_lb']:+.2f} lb",
                delta_color="inverse",
            )
            st.caption(KW_VS_KWH)
            analogy_lines = analogize(co2["co2_reduction_lb"], money["savings_usd"], avg_intensity, avg_rate)
            for line in analogy_lines:
                st.write(line)
            st.caption(SCALE_NOTE)

    with block("whole-house-meaning", "What this means"):
        if grid_result is None or money is None:
            st.info("Grid data isn't available, so narration is skipped.")
        else:
            load_summary = {"financial_impact": money, "environmental_impact": co2}
            description = " ".join(f"{change.name}: {change.description}" for change in changes)
            try:
                st.write(narrate_change(grid_result["mix"], load_summary, description, analogy_lines))
            except RuntimeError as exc:
                st.warning(f"Narration unavailable: {exc}")

    with st.expander("Energy units cheat sheet (W, kW, MW, kWh...)"):
        st.markdown(WORKED_EXAMPLE)
        st.markdown("**Power**: how fast energy is being used")
        st.table(pd.DataFrame(POWER_UNITS).set_index("Unit"))
        st.markdown("**Energy**: how much was used over time")
        st.table(pd.DataFrame(ENERGY_UNITS).set_index("Unit"))

st.page_link("app_pages/money_view.py", label="Experience the status quo for home energy management")
