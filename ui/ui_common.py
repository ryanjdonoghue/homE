"""Helpers shared by the planner and money-view pages."""

import logging

import altair as alt
import pandas as pd
import streamlit as st

from core.grid_data import get_grid_mix, get_hourly_grid_mix
from core.home_changes import CHANGES
from ui import components
from ui.theme import DATA_NAIVE, DATA_YOURS, PLAN

NAIVE_DASH, YOURS_DASH = [6, 4], [1, 0]  # naive is dashed, yours solid: distinguishable without color


# The order a visitor walks through the house: in from the driveway, through the living spaces, to the utility room.
HOUSE_WALK = [("Driveway", "EV charging"), ("Living spaces", "Lighting"), ("Utility room", "Water heater")]


def house_walk():
    """(room label, ScheduleChange) pairs in walking order."""
    by_name = {change.name: change for change in CHANGES}
    return [(room, by_name[name]) for room, name in HOUSE_WALK]


def format_hour_ampm(hour: int) -> str:
    period = "AM" if hour < 12 else "PM"
    display_hour = hour % 12 or 12
    return f"{display_hour} {period}"


def format_hour_range(hours: list[int]) -> str:
    hours = sorted(hours)
    if len(hours) == 1:
        return format_hour_ampm(hours[0])
    return f"{format_hour_ampm(hours[0])}–{format_hour_ampm(hours[-1])}"


def delta_style(change: float, decimals: int = 2, unit: str = "") -> dict:
    """st.metric delta arguments for `change` (+ increase, - decrease): red up for an increase, green down for a
    decrease, and a gray pill with no arrow when it rounds to zero."""
    if round(change, decimals) == 0:
        return {"delta": f"{0:.{decimals}f}{unit}", "delta_color": "off", "delta_arrow": "off"}
    return {"delta": f"{change:+.{decimals}f}{unit}", "delta_color": "inverse"}


def impact_metric(column, good_label: str, bad_label: str, value: float, unit: str) -> None:
    """Metric whose label flips (e.g. saved -> increase) and whose arrow points the way the quantity moves
    (up = increase, down = decrease), red for an increase and green for a decrease; gray with no arrow at zero."""
    amount = f"${abs(value):.2f}" if unit == "$" else f"{abs(value):.2f} {unit}"
    sign = "-" if value >= 0 else "+"
    if round(value, 2) == 0:
        column.metric(good_label, amount, **delta_style(0.0))
        return
    column.metric(good_label if value >= 0 else bad_label, amount, f"{sign}{amount}", delta_color="inverse")


def format_schedule(change, starts: list[int]) -> str:
    """e.g. 'Evening charge: 11 PM–3 AM', one entry per routine."""
    parts = []
    for segment, start in zip(change.segments, starts):
        end = (start + segment.hours) % 24
        parts.append(f"{segment.label}: {format_hour_ampm(start)}–{format_hour_ampm(end)}")
    return " · ".join(parts)


def apply_starts(change, starts: list[int]) -> None:
    """Button callback: push an optimizer result into the start-time sliders."""
    for segment, start in zip(change.segments, starts):
        st.session_state[f"{change.name}-{segment.label}-start"] = start


# Grid data is re-fetched from EIA on every call; cache so slider moves don't re-hit the API.
REFRESH_SECONDS = 3600  # everything refreshes hourly: EIA publishes hourly, and weather is fine at that cadence
cached_grid_mix = st.cache_data(ttl=REFRESH_SECONDS)(get_grid_mix)
cached_hourly_grid_mix = st.cache_data(ttl=REFRESH_SECONDS)(get_hourly_grid_mix)


def load_curve_chart(
    baseline_curve: list[float],
    modified_curve: list[float],
    modified_label: str = "Your schedule",
    y_title: str = "Household load (kW)",
) -> None:
    """Line chart of kW by hour: naive schedule vs a modified one."""
    chart_data = pd.DataFrame(
        {
            "hour": list(range(24)) * 2,
            "kw": baseline_curve + modified_curve,
            "schedule": ["Naive schedule"] * 24 + [modified_label] * 24,
        }
    )
    chart = (
        alt.Chart(chart_data)
        .mark_line(strokeWidth=2.5)
        .encode(
            x=alt.X(
                "hour:Q",
                title="Time of day",
                axis=alt.Axis(values=[0, 3, 6, 9, 12, 15, 18, 21], labelExpr=(
                    "datum.value == 0 ? '12 AM' : datum.value < 12 ? datum.value + ' AM' : "
                    "datum.value == 12 ? '12 PM' : (datum.value - 12) + ' PM'"
                )),
            ),
            y=alt.Y("kw:Q", title=y_title),
            color=alt.Color(
                "schedule:N",
                title="Schedule",
                scale=alt.Scale(domain=["Naive schedule", modified_label], range=[DATA_NAIVE, DATA_YOURS]),
            ),
            strokeDash=alt.StrokeDash(
                "schedule:N",
                title="Schedule",
                scale=alt.Scale(domain=["Naive schedule", modified_label], range=[NAIVE_DASH, YOURS_DASH]),
            ),
            tooltip=[alt.Tooltip("schedule:N"), alt.Tooltip("hour:Q", title="Hour"), alt.Tooltip("kw:Q", title="kW", format=".2f")],
        )
    )
    st.altair_chart(chart, width="stretch")


# ---------------------------------------------------------------------------------------------
# Grid demand state (live, or the most recent cached copy) shared by the planner and the conserve page.

OKABE_ITO_BLUE, OKABE_ITO_SKY, OKABE_ITO_ORANGE, OKABE_ITO_VERMILLION = "#0072B2", "#56B4E9", "#E69F00", "#D55E00"

SOURCE_BADGES = {
    "live": ("Live data", "PJM demand from the EIA (latest completed hour, typically 1 to 2 hours behind), weather from Open-Meteo."),
    "cached": ("Cached data", "Live data was unavailable, so this is the most recent saved copy."),
}


@st.cache_resource
def cached_forecaster():
    from forecast.service import get_default_forecaster

    return get_default_forecaster()


@st.cache_data(ttl=REFRESH_SECONDS, show_spinner="Loading grid demand...")
def _grid_state_cached():
    from demand.providers import get_provider
    from core.grid_state import build_grid_state
    from forecast.service import get_default_rate_fn

    return build_grid_state(get_provider(), cached_forecaster(), rate_fn=get_default_rate_fn())


def cached_grid_state():
    """GridState for PJM, or None if live data and the forecaster can't produce one.

    Failures are not cached (st.cache_data would otherwise pin None for the whole TTL) and are logged.
    """
    try:
        return _grid_state_cached()
    except Exception:  # noqa: BLE001 - the app must keep working with the static price table
        logging.getLogger(__name__).exception("grid state failed to build")
        return None


def source_badge(state) -> None:
    """Visible data-source indicator. Text and glyph, not just color, so it is not color-dependent."""
    label, detail = SOURCE_BADGES[state.source]
    components.source_badge(state.source, label, detail, state.note)


def context_caption(ctx) -> None:
    """Say where the day's prices and emissions come from, and warn when either is a stand-in."""
    left_out = f" ({ctx.uncounted_share:.0%} of generation had no published factor and is left out.)" if ctx.uncounted_share >= 0.005 else ""
    st.caption(f"Prices: {ctx.rate_source}. Emissions: {ctx.carbon_source}.{left_out}")
    if ctx.uses_fallback:
        st.warning("Some grid data is unavailable, so part of this page uses a stand-in, named above.")


def stress_chart(state, hours_each_side: int | None = None) -> None:
    """Observed demand and forecast with its uncertainty band; strained hours are marked."""
    from demand.types import REGIONS

    tz = REGIONS[state.region].timezone

    def local(index):
        return index.tz_convert(tz).tz_localize(None)

    fc = state.forecast.to_frame()
    if hours_each_side is not None:
        fc = fc.iloc[:hours_each_side]
    fc = fc.assign(time=local(fc.index), gw=lambda d: d["point"] / 1000, lo=lambda d: d["lower"] / 1000, hi=lambda d: d["upper"] / 1000)
    obs = state.observed.loc[state.observed.index >= state.now - pd.Timedelta(hours=hours_each_side or 24)]
    obs = pd.DataFrame({"time": local(obs.index), "gw": obs.to_numpy() / 1000})
    elevated, strained = (t / 1000 for t in state.thresholds)
    strained_hours = fc[fc["point"] >= state.thresholds[1]].assign(top=strained * 1.15, bottom=0)

    x = alt.X("time:T", title="Local time", axis=alt.Axis(format="%-I %p"))
    y = alt.Y("gw:Q", title="Demand (GW)", scale=alt.Scale(zero=False))
    band = alt.Chart(fc).mark_area(opacity=0.25, color=OKABE_ITO_SKY).encode(
        x=x, y=alt.Y("lo:Q", scale=alt.Scale(zero=False)), y2="hi:Q"
    )
    forecast_line = alt.Chart(fc).mark_line(strokeWidth=2.5, color=OKABE_ITO_BLUE).encode(
        x=x, y=y, tooltip=[alt.Tooltip("time:T", title="Time"), alt.Tooltip("gw:Q", title="Forecast GW", format=".1f"),
                           alt.Tooltip("lo:Q", title="Low GW", format=".1f"), alt.Tooltip("hi:Q", title="High GW", format=".1f")]
    )
    observed_line = alt.Chart(obs).mark_line(strokeWidth=2.5, color=PLAN.ink, strokeDash=[5, 3]).encode(
        x=x, y=y, tooltip=[alt.Tooltip("time:T", title="Time"), alt.Tooltip("gw:Q", title="Observed GW", format=".1f")]
    )
    rules = alt.Chart(pd.DataFrame({"gw": [elevated, strained], "label": ["Elevated", "Strained"]})).mark_rule(
        strokeDash=[2, 4], color=OKABE_ITO_VERMILLION
    ).encode(y="gw:Q")
    labels = alt.Chart(pd.DataFrame({"gw": [elevated, strained], "label": ["Elevated above", "Strained above"]})).mark_text(
        align="left", dx=4, dy=-6, color=OKABE_ITO_VERMILLION
    ).encode(y="gw:Q", text="label:N", x=alt.value(4))
    layers = [band, forecast_line, observed_line, rules, labels]
    if len(strained_hours):
        layers.insert(0, alt.Chart(strained_hours).mark_bar(opacity=0.12, color=OKABE_ITO_VERMILLION, size=14).encode(x="time:T", y="top:Q", y2="bottom:Q"))
    st.altair_chart(alt.layer(*layers).properties(height=320), width="stretch")
    st.caption(
        "Solid blue: forecast, with a shaded band calibrated to 90% (it covered about 73% of hours in testing, so it is too narrow). Dashed black: observed. "
        "Dotted horizontal lines: this month's 'elevated' (75th percentile) and 'strained' (90th) demand, from the past years' demand in the previous, current and next month."
    )


@st.cache_data(ttl=REFRESH_SECONDS)
def cached_recent_pjm_mix(now_hour: str):
    """PJM generation by fuel (MW, UTC) for the last three days, used to anchor and adjust today's carbon curve.
    `now_hour` only keys the cache so it refreshes hourly. Returns None if EIA cannot supply it."""
    from demand.providers import fetch_eia_fuel_mix
    from demand.types import REGIONS, ProviderError

    end = pd.Timestamp(now_hour, tz="UTC") + pd.Timedelta(hours=1)
    try:
        return fetch_eia_fuel_mix(REGIONS["PJM"], end - pd.Timedelta(days=3), end)
    except ProviderError:
        return None


def cached_hourly_context():
    """The day's HourlyContext (demand, price, carbon), shared by every page. Raises RuntimeError if neither the fuel
    mix nor the demand forecast can be loaded. Its inputs are cached, so building it again is cheap."""
    from core.hourly_context import build_hourly_context
    from forecast.service import get_default_response

    state = cached_grid_state()
    try:
        mix = cached_hourly_grid_mix("PJM")["by_hour"]  # the region the demand forecast covers
    except RuntimeError:
        mix = None
    recent = response = None
    if state is not None:
        recent = cached_recent_pjm_mix(state.now.strftime("%Y-%m-%dT%H"))
        response = get_default_response() if recent is not None else None
    return build_hourly_context(state, mix, recent, response)
