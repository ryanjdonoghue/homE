"""Planner page: walk through the house (driveway, living spaces, utility room), reschedule each asset,
then see the whole-house impact."""

import pandas as pd
import streamlit as st

from ui.analogies import analogize
from ui.components import block, section, section_header
from ui.content import CHEAPEST_NUDGE, KW_VS_KWH, OPTIMIZE_HELP, SCALE_NOTE, SCHEDULE_WHY
from demand.types import REGIONS
from core.impact import environmental_impact, financial_impact
from core.load_model import baseline_household
from ui.fuel_mix import fuel_mix_chart
from core.optimize import optimization_options, whole_house_options
from ui.ui_common import (
    apply_starts,
    cached_grid_mix,
    cached_grid_state,
    cached_hourly_context,
    context_caption,
    format_hour_ampm,
    format_hour_range,
    format_schedule,
    house_walk,
    delta_style,
    impact_metric,
    load_curve_chart,
    source_badge,
)
from ui.units import ENERGY_UNITS, POWER_UNITS, WORKED_EXAMPLE


def _signed(change: float, fmt: str) -> str:
    """+$0.12 for an increase, -$0.60 for a decrease, and no sign when it rounds to zero."""
    text = fmt.format(abs(change))
    return fmt.format(0) if round(change, 2) == 0 else f"{'+' if change > 0 else '-'}{text}"


def asset_section(step: int, room: str, change, baseline, ctx):
    """One stop on the walk: describe the asset, optimize it, fine-tune it, show its impact.

    Returns the chosen start hours so the whole-house summary can combine the stops.
    """
    slug = change.name.lower().replace(" ", "-")
    rates, carbon_curve = list(ctx.rates), list(ctx.carbon_lb_per_kwh)
    avg_intensity, avg_rate = ctx.avg_intensity, ctx.avg_rate
    demand = list(ctx.demand_mw) if ctx.demand_mw else None
    with section(slug):
        section_header(change.name, eyebrow=room, step=step)
        st.caption(change.description)

        options = optimization_options(baseline, change, carbon_curve, rates, demand)

        with block(f"{slug}-optimize", "Let the app find the best schedule", OPTIMIZE_HELP):
            option_cols = st.columns(len(options))
            for column, option in zip(option_cols, options):
                with column, st.container(border=True, key=f"option-{slug}-{option.goal.lower()}"):
                    st.markdown(f"##### {option.goal}")
                    st.caption(format_schedule(change, option.starts))
                    impact_metric(st, "Daily cost saved", "Daily cost increase", option.money["savings_usd"], "$")
                    impact_metric(st, "Daily CO2 avoided", "Daily CO2 increase", option.co2["co2_reduction_lb"], "lb")
                    if option.grid_gw is not None:
                        st.caption(f"Grid demand when it runs: {option.grid_gw:.1f} GW (forecast)")
                    for line in analogize(
                        option.co2["co2_reduction_lb"], option.money["savings_usd"], avg_intensity, avg_rate
                    ):
                        st.caption(line)
                    st.button(
                        "Apply this schedule",
                        key=f"apply-{change.name}-{option.goal}",
                        on_click=apply_starts,
                        args=(change, option.starts),
                    )

        starts = []
        with block(f"{slug}-tune", "Or fine-tune it yourself", "Each routine runs for a fixed number of hours at a fixed power; you choose when it starts."):
            rated_kw = change.rated_kw(baseline)
            for segment in change.segments:
                st.markdown(f"**{segment.label}**: naive schedule {format_hour_range(segment.naive_hours)}")
                start_key = f"{change.name}-{segment.label}-start"
                # Keep the run inside the routine's period (morning stays before noon, evening after).
                start_options = segment.start_hours()
                if st.session_state.get(start_key, segment.naive_start) not in start_options:
                    st.session_state[start_key] = segment.naive_start
                start_hour = st.select_slider(
                    f"{segment.label}: new start time",
                    options=start_options,
                    value=segment.naive_start,
                    format_func=format_hour_ampm,
                    key=start_key,
                )
                st.caption(
                    f"Runs {segment.hours} h at {rated_kw:g} kW = {rated_kw * segment.hours:.1f} kWh, "
                    f"{format_hour_ampm(start_hour)} to {format_hour_ampm((start_hour + segment.hours) % 24)}."
                )
                starts.append(start_hour)

            modified = change.apply(baseline, starts)
            asset_baseline = change.asset_curve(baseline)
            asset_modified = change.asset_curve(modified)
            load_curve_chart(asset_baseline, asset_modified, y_title=f"{change.name} load (kW)")

        with block(f"{slug}-impact", "Impact"):
            money = financial_impact(asset_baseline, asset_modified, rates)
            co2 = environmental_impact(asset_baseline, asset_modified, carbon_curve)
            col1, col2, col3 = st.columns([1, 1, 2])
            col1.metric(
                f"{change.name} daily cost",
                f"${money['modified_cost_usd']:.2f}",
                **delta_style(-money['savings_usd']),
            )
            col2.metric(
                f"{change.name} daily CO2",
                f"{co2['modified_co2_lb']:.2f} lb",
                **delta_style(-co2['co2_reduction_lb'], unit=" lb"),
            )
            with col3:
                for line in analogize(co2["co2_reduction_lb"], money["savings_usd"], avg_intensity, avg_rate):
                    st.write(line)

            # Counter-nudge: if the user chose the cheapest schedule, show what that gave up.
            by_goal = {option.goal: option for option in options}
            cheapest, cleanest = by_goal["Cheapest"], by_goal["Cleanest"]
            extra_co2 = cleanest.co2["co2_reduction_lb"] - co2["co2_reduction_lb"]
            if starts == cheapest.starts and cheapest.starts != cleanest.starts and extra_co2 > 0.01:
                extra_cost = money["savings_usd"] - cleanest.money["savings_usd"]
                st.warning(
                    f"{CHEAPEST_NUDGE}\n\nThe cleanest schedule would avoid **{extra_co2:.1f} lb more CO2** per day "
                    f"and cost **${extra_cost:.2f} more**. "
                    + " ".join(analogize(extra_co2, 0.0, avg_intensity, avg_rate))
                )
    return starts


# ---- Page ----------------------------------------------------------------------------------

st.title("Flipping the Switch")
st.write("Walk through the house from the driveway to the utility room, and choose when each asset uses power.")
st.caption(SCHEDULE_WHY)

# Fetch everything the sections need up front, so each section below is pure layout.
grid_state = cached_grid_state()
baseline = baseline_household()
try:
    ctx = cached_hourly_context()
except RuntimeError as exc:
    st.error(str(exc))
    st.stop()

grid_result = None
grid_mix_error = None
try:
    grid_result = cached_grid_mix()
except RuntimeError as exc:
    grid_mix_error = str(exc)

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
            "Prices are modelled from today's forecast demand there (a fuel-cost model scaled to one published time-of-use tariff), not your own utility's rates."
        )
    context_caption(ctx)

# ---- The walk: driveway -> living spaces -> utility room -----------------------------------
house = baseline
changes = []
for step, (room, change) in enumerate(house_walk(), start=1):
    starts = asset_section(step, room, change, baseline, ctx)
    # Each change only touches its own appliance, so the stops combine into one whole-house schedule.
    house = change.apply(house, starts)
    changes.append(change)

# ---- Whole house ---------------------------------------------------------------------------
money = co2 = None
with section("whole-house"):
    section_header("Whole house", eyebrow="Your results")

    with block("whole-house-schedule", "All three schedules together"):
        load_curve_chart(baseline.hourly_load_kw(), house.hourly_load_kw())

    with block("whole-house-impact", "Total impact"):
        money = financial_impact(baseline.hourly_load_kw(), house.hourly_load_kw(), list(ctx.rates))
        co2 = environmental_impact(baseline.hourly_load_kw(), house.hourly_load_kw(), list(ctx.carbon_lb_per_kwh))
        col1, col2 = st.columns(2)
        col1.metric(
            "Whole-house daily cost",
            f"${money['modified_cost_usd']:.2f}",
            **delta_style(-money['savings_usd']),
        )
        col2.metric(
            "Whole-house daily CO2",
            f"{co2['modified_co2_lb']:.2f} lb",
            **delta_style(-co2['co2_reduction_lb'], unit=" lb"),
        )
        st.caption(KW_VS_KWH)
        for line in analogize(co2["co2_reduction_lb"], money["savings_usd"], ctx.avg_intensity, ctx.avg_rate):
            st.write(line)
        st.caption(SCALE_NOTE)


    with block("whole-house-compare", "Cheapest vs balanced vs cleanest", "All three appliances scheduled for each goal, against the same forecast."):
        compare = whole_house_options(baseline, changes, list(ctx.carbon_lb_per_kwh), list(ctx.rates), list(ctx.demand_mw) if ctx.demand_mw else None)
        st.table(pd.DataFrame(
            {
                goal: {
                    "Daily cost change": _signed(-r["money"]["savings_usd"], "${:.2f}"),
                    "Daily CO2 change": _signed(-r["co2"]["co2_reduction_lb"], "{:.2f} lb"),
                    "Grid demand when it runs": f"{r['grid_gw']:.1f} GW" if r["grid_gw"] is not None else "n/a",
                }
                for goal, r in compare.items()
            }
        ))
        gap = compare["Cleanest"]["co2"]["co2_reduction_lb"] - compare["Cheapest"]["co2"]["co2_reduction_lb"]
        extra = compare["Cheapest"]["money"]["savings_usd"] - compare["Cleanest"]["money"]["savings_usd"]
        if gap > 0.01:
            st.caption(f"The cheapest schedule leaves **{gap:.2f} lb of CO2 per day** on the table; choosing the cleanest costs **${extra:.2f}** a day more. The choice is yours.")
        else:
            st.caption("Today the cheapest and cleanest schedules give the same CO2 result.")

    with st.expander("Energy units cheat sheet (W, kW, MW, kWh...)"):
        st.markdown(WORKED_EXAMPLE)
        st.markdown("**Power**: how fast energy is being used")
        st.table(pd.DataFrame(POWER_UNITS).set_index("Unit"))
        st.markdown("**Energy**: how much was used over time")
        st.table(pd.DataFrame(ENERGY_UNITS).set_index("Unit"))

st.page_link("app_pages/money_view.py", label="Experience the status quo for home energy management")
