"""Money view: the savings-only framing, walked through the house, with reveal-on-click commentary on what it hides."""

import streamlit as st

from ui.analogies import analogize
from ui.components import block, section, section_header
from ui.content import MONEY_COMMENTARY, MONEY_INTRO
from core.contrast import money_view_summary
from core.impact import hourly_carbon_intensity
from core.load_model import baseline_household
from ui.theme import MONEY, inject_theme
from ui.ui_common import (
    cached_hourly_grid_mix,
    format_hour_ampm,
    format_windows,
    house_walk,
    impact_metric,
    load_curve_chart,
)

REVEAL_ALL_KEY = "money-reveal-all"


def missing(key: str, render) -> None:
    """A 'What's missing?' toggle placed directly under the content it comments on.

    `render` draws the commentary; it shows when this toggle or 'Reveal everything' is on. While reveal-all is
    on, the toggle is shown on and disabled, so what you see matches what is happening.
    """
    reveal_all = st.session_state.get(REVEAL_ALL_KEY, False)
    if reveal_all:
        st.toggle("**What's missing?**", value=True, disabled=True, key=f"money-reveal-{key}-locked")
        shown = True
    else:
        shown = st.toggle("**What's missing?**", key=f"money-reveal-{key}")
    if shown:
        with st.container(key=f"reveal-{key}"):  # styled as a dark-red-ruled callout (theme.LAYOUT_RULES)
            render()


def asset_section(step: int, room: str, change, summary: dict) -> None:
    """One stop on the walk: this asset's savings, its load chart, and what the money framing leaves out."""
    slug = change.name.lower().replace(" ", "-")
    with section(slug):
        section_header(change.name, eyebrow=room, step=step)

        with block(f"{slug}-savings", "Your savings"):
            col1, col2, col3 = st.columns(3)
            impact_metric(col1, "Saved per month", "Extra cost per month", summary["monthly_savings_usd"], "$")
            impact_metric(col2, "Saved per year", "Extra cost per year", summary["annual_savings_usd"], "$")
            col3.metric(
                f"{change.name} daily bill",
                f"${summary['cheapest_cost_usd']:.2f}",
                f"{-summary['daily_savings_usd']:+.2f}",
                delta_color="inverse",
            )
            st.caption(f"Best schedule for your bill: {format_windows(change, summary['windows'])}")
            for line in analogize(0.0, summary["daily_savings_usd"], summary["avg_intensity"], summary["avg_rate"]):
                st.write(line)
            missing(f"{slug}-savings", lambda: st.markdown(MONEY_COMMENTARY["savings"].format(kwh=summary["baseline_kwh"])))

        with block(f"{slug}-chart", "When you'd use power"):
            load_curve_chart(summary["baseline_curve"], summary["cheapest_curve"], "Cheapest schedule")

            def chart_commentary():
                before_hour, before_kw = summary["peak_before"]
                after_hour, after_kw = summary["peak_after"]
                if summary["intensity_after"] < summary["intensity_before"] - 0.005:
                    verdict = "Here the cheaper hours happen to be cleaner too, but the bill would look the same either way."
                else:
                    verdict = "Here the cheaper hours are no cleaner, and the bill would look just as good."
                if before_hour == after_hour:
                    peak_sentence = (
                        f"Your highest-load hour stays at **{format_hour_ampm(before_hour)}**, "
                        f"changing from {before_kw:.1f} kW to {after_kw:.1f} kW."
                    )
                else:
                    peak_sentence = (
                        f"Your highest-load hour moves from **{format_hour_ampm(before_hour)}** ({before_kw:.1f} kW) "
                        f"to **{format_hour_ampm(after_hour)}** ({after_kw:.1f} kW)."
                    )
                st.markdown(
                    MONEY_COMMENTARY["chart"].format(
                        before=summary["intensity_before"],
                        after=summary["intensity_after"],
                        verdict=verdict,
                        peak_sentence=peak_sentence,
                    )
                )

            missing(f"{slug}-chart", chart_commentary)

        with block(f"{slug}-bottom", "Bottom line for this asset"):
            st.success(f"Switch to this schedule and keep about **${summary['annual_savings_usd']:.0f} a year**.")

            def co2_commentary():
                co2_change = summary["co2_reduction_lb"]
                co2_phrase = (
                    f"avoids {co2_change:.1f} lb of CO2 a day"
                    if co2_change >= 0
                    else f"adds {-co2_change:.1f} lb of CO2 a day"
                )
                if summary["extra_co2_vs_cleanest_lb"] < 0.05:
                    cleanest_sentence = "For this asset the cheapest and cleanest schedules are the same, so nothing is lost here."
                else:
                    analogy = " ".join(
                        analogize(summary["extra_co2_vs_cleanest_lb"], 0.0, summary["avg_intensity"], summary["avg_rate"])
                    ).replace("This avoids CO2 equal to", "That's about the CO2 from")
                    cleanest_sentence = (
                        f"The cleanest schedule would do **{summary['extra_co2_vs_cleanest_lb']:.1f} lb/day better** on CO2 "
                        f"and cost **${summary['extra_cost_of_cleanest_usd']:.2f}/day more**. {analogy}"
                    )
                st.markdown(MONEY_COMMENTARY["co2"].format(co2_phrase=co2_phrase, cleanest_sentence=cleanest_sentence))

            missing(f"{slug}-co2", co2_commentary)


# ---- Page ----------------------------------------------------------------------------------

inject_theme(MONEY, accents=True)  # dark-red identity for the status-quo view

st.title("The money view")
st.caption(MONEY_INTRO)
st.toggle("Reveal everything", key=REVEAL_ALL_KEY)
st.page_link("app_pages/planner.py", label="Back to the full planner")

try:
    carbon_curve = hourly_carbon_intensity(cached_hourly_grid_mix()["by_hour"])
except RuntimeError as exc:
    st.error(str(exc))
    st.stop()

house = baseline_household()
total_annual = 0.0
for step, (room, change) in enumerate(house_walk(), start=1):
    summary = money_view_summary(house, change, carbon_curve)
    total_annual += summary["annual_savings_usd"]
    asset_section(step, room, change, summary)

with section("total"):
    section_header("Bottom line", eyebrow="Total")
    st.success(f"Switch all three to these schedules and keep about **${total_annual:.0f} a year**.")
    missing("scale", lambda: st.markdown(MONEY_COMMENTARY["scale"]))

st.page_link("app_pages/planner.py", label="Experience a shift away from monetary prioritization")
