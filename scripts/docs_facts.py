"""Every number the README and METHODS quote from a result, computed from the committed result files or the code.

Why this exists: documents that quote results drift as soon as the code or data changes. Here each quoted figure has a
name, is computed from `docs/*.csv`, the history files or code constants, and is formatted exactly as the prose states
it. Three things use it:
  * `python scripts/build_docs.py --write` fills the tables between `<!-- GENERATED:name -->` markers in METHODS.
  * `tests/test_docs_numbers.py` fails if a table is out of date or a quoted figure is missing from its document, so a
    changed result cannot leave a stale number behind.
  * `python scripts/regenerate_all.py` re-runs the evaluations, rewrites the result files, then refreshes the tables.
Figures that come from one-off runs and cannot be regenerated are not here; METHODS marks them as such.
"""

from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
HISTORY = ROOT / "demand" / "history"
README, METHODS = ROOT / "README.md", DOCS / "METHODS.md"


def _csv(name: str, **kw) -> pd.DataFrame:
    return pd.read_csv(DOCS / name, **kw)


def _n(x: float, places: int = 2) -> str:
    return f"{x:,.{places}f}"


def _signed(x: float, places: int = 2) -> str:
    return f"{x:+.{places}f}"


def _hours(hour: int) -> str:
    return f"{hour % 12 or 12} {'AM' if hour % 24 < 12 else 'PM'}"


def _span(start: int, hours: int) -> str:
    return f"{_hours(start)} to {_hours(start + hours)}"


# ------------------------------------------------------------------------------------------- facts


def forecast_facts() -> dict[str, tuple[str, tuple[Path, ...]]]:
    r = _csv("forecast_results.csv", index_col=[0, 1])
    gbm_f, gbm_o = r.loc[("gbm", "forecast")], r.loc[("gbm", "observed")]
    reg_f, reg_o = r.loc[("regression", "forecast")], r.loc[("regression", "observed")]
    pjm = r.loc[("pjm_day_ahead", "own forecast")]
    cover = pd.concat([r.loc["regression"]["coverage_90"], r.loc["gbm"]["coverage_90"]])
    bias = _csv("forecast_bias_by_year.csv", index_col=0)["mean_log_error_%"]
    both = (README, METHODS)
    return {
        "gbm_forecast_mape": (_n(gbm_f["MAPE_%"]), both),
        "pjm_mape": (_n(pjm["MAPE_%"]), both),
        "gbm_forecast_rmse": (_n(gbm_f["RMSE_MW"], 0), (METHODS,)),
        "pjm_rmse": (_n(pjm["RMSE_MW"], 0), (METHODS,)),
        "gbm_forecast_peak_mape": (_n(gbm_f["peak_hours_MAPE_%"]), (METHODS,)),
        "pjm_peak_mape": (_n(pjm["peak_hours_MAPE_%"]), (METHODS,)),
        "forecast_test_hours": (_n(gbm_f["n_hours"], 0), (METHODS,)),
        "gbm_weather_cost": (f"{gbm_f['MAPE_%'] - gbm_o['MAPE_%']:.1f}", (METHODS,)),
        "regression_weather_cost": (_n(reg_f["MAPE_%"] - reg_o["MAPE_%"]), (METHODS,)),
        "coverage_range": (f"{cover.min():.2f}-{cover.max():.2f}", (METHODS,)),
        "coverage_pct_range": (f"{cover.min() * 100:.0f}-{cover.max() * 100:.0f}%", (README,)),
        "bias_2024": (_signed(bias[2024]) + "%", (METHODS,)),
        "bias_2025": (_signed(bias[2025]) + "%", (METHODS,)),
        "bias_2026": (_signed(bias[2026]) + "%", (METHODS,)),
    }


def fuel_mix_facts() -> dict[str, tuple[str, tuple[Path, ...]]]:
    acc = _csv("fuel_mix_results.csv", index_col=0)
    win = _csv("fuel_mix_window_results.csv", index_col=0)
    slopes = _csv("fuel_mix_response.csv", index_col=0)["MW_per_1000MW_demand"]
    link = _csv("fuel_mix_link.csv", index_col=0)["value"]
    ctx = _csv("fuel_mix_context.csv", index_col=0)["value"]
    yday, fc = acc.loc["yesterday"], acc.loc["demand_response_forecast_demand"]
    seasons = [link[f"slope_per_10pct_{s}"] for s in ("spring", "summer", "fall")]
    w4 = win["4h_window"]
    m = (METHODS,)
    return {
        "slope_gas": (f"{slopes['NG']:.0f}", m),
        "slope_coal": (f"{slopes['COL']:.0f}", m),
        "slope_hydro": (f"{slopes['WAT']:.0f}", m),
        "slope_other": (f"{slopes['OTH']:.0f}", m),
        "slope_oil": (f"{slopes['OIL']:.0f}", m),
        "slope_total": (f"{slopes.sum():.0f}", m),  # signed: nuclear, solar and wind are about -1 each
        "link_corr": (f"{link['corr_all']:.2f}", m),
        "link_slope_all": (f"{link['slope_per_10pct_all']:.3f}", m),
        "link_slope_winter": (f"{link['slope_per_10pct_winter']:.3f}", m),
        "link_slope_other_seasons": (f"+{min(seasons):.3f} to +{max(seasons):.3f}", m),
        "busiest_intensity": (f"{link['mean_ci_busiest_5pct_hours']:.3f}", m),
        "all_hours_intensity": (f"{link['mean_ci_all_hours']:.3f}", m),
        "fuel_mix_test_hours": (_n(fc["n_hours"], 0), m),
        "fuel_mix_gain_overall": (f"{100 * (1 - fc['MAE_lb_per_kwh'] / yday['MAE_lb_per_kwh']):.0f}%", m),
        "fuel_mix_gain_shifted": (
            f"{100 * (1 - fc['MAE_when_demand_5pct_off_yesterday'] / yday['MAE_when_demand_5pct_off_yesterday']):.0f}%",
            m,
        ),
        "window_model": (f"{w4['demand_response_forecast_demand']:.3f}", m),
        "window_yesterday": (f"{w4['yesterday']:.3f}", m),
        "window_best": (f"{w4['best_possible']:.3f}", m),
        "window_fixed": (f"{w4['fixed_18h']:.3f}", m),
        "window_gain": (f"{100 * (1 - w4['demand_response_forecast_demand'] / w4['fixed_18h']):.0f}%", m),
        "window_gain_best": (f"{100 * (1 - w4['best_possible'] / w4['fixed_18h']):.0f}%", m),
        "mean_intensity": (f"{ctx['mean_intensity_lb_per_kwh']:.3f}", m),
        "intensity_swing": (f"{ctx['mean_within_day_swing_lb_per_kwh']:.3f}", m),
        "intensity_swing_pct": (f"{100 * ctx['mean_within_day_swing_lb_per_kwh'] / ctx['mean_intensity_lb_per_kwh']:.0f}%", m),
    }


def price_facts() -> dict[str, tuple[str, tuple[Path, ...]]]:
    s = _csv("price_model_summary.csv", index_col=0)["value"]
    sh = _csv("price_model_shares.csv", index_col=0)
    m = (METHODS,)
    pct = lambda x: f"{100 * x:.0f}%"
    return {
        "price_mean": (f"${s['mean_usd_per_mwh']:.0f}", m),
        "price_percentiles": (f"${s['p10']:.0f}/${s['p50']:.0f}/${s['p90']:.0f}/${s['p99']:.0f}", m),
        "price_lowest_band": (f"${s['mean_lowest_demand_band']:.0f}", m),
        "price_highest_band": (f"${s['mean_highest_demand_band']:.0f}", m),
        "price_january": (f"${s['mean_january']:.0f}", m),
        "price_may": (f"${s['mean_may']:.0f}", m),
        "price_day_range": (f"${s['mean_within_day_range']:.0f}", m),
        "price_day_range_pct": (f"{100 * s['mean_within_day_range'] / s['mean_usd_per_mwh']:.0f}%", m),
        "share_gas": (f"gas {pct(sh['NG'].iloc[0])} to {pct(sh['NG'].iloc[-1])}", m),
        "share_coal": (f"coal between {pct(sh['COL'].min())} and {pct(sh['COL'].max())}", m),
        "share_oil": (f"petroleum {100 * sh['OIL'].iloc[0]:.1f}% to {pct(sh['OIL'].iloc[-1])}", m),
    }


def data_facts() -> dict[str, tuple[str, tuple[Path, ...]]]:
    hourly = pd.read_csv(HISTORY / "pjm_hourly.csv", index_col=0, parse_dates=True)
    mix = pd.read_csv(HISTORY / "pjm_fuel_mix.csv", index_col=0, parse_dates=True)
    costs = pd.read_csv(HISTORY / "pjm_fuel_costs.csv", index_col=0, parse_dates=True)
    audit = _csv("forecast_weather_audit.csv")
    audit["year"] = audit["month"].str[:4]
    by_year = audit.groupby("year")[["covered_hours", "hours"]].sum()
    coverage = by_year["covered_hours"] / by_year["hours"]
    months_ok = int((audit["coverage_%"] >= 99).sum())
    m = (METHODS,)
    return {
        "hourly_rows": (f"{len(hourly):,}", m),
        "hourly_end": (f"{hourly.index.max():%Y-%m-%d}", m),
        "hourly_invalid": (f"{int(hourly['demand_mw'].isna().sum())}", m),
        "mix_rows": (f"{len(mix):,}", m),
        "mix_end": (f"{mix.index.max():%Y-%m-%d}", m),
        "fuel_cost_span": (f"{costs.index.min():%Y-%m} to {costs.index.max():%Y-%m}", m),
        "audit_months_covered": (f"{months_ok}", m),
        "audit_months_total": (f"{len(audit)}", m),
        "audit_coverage_2021": (f"{100 * coverage['2021']:.1f}%", m),
        "audit_coverage_2023": (f"{100 * coverage['2023']:.1f}%", m),
        "audit_coverage_2024": (f"{100 * coverage['2024']:.1f}%", m),
    }


def code_facts() -> dict[str, tuple[str, tuple[Path, ...]]]:
    from core.home_changes import CHANGES
    from core.impact import CO2_LB_PER_MMBTU, EMISSIONS_LB_PER_MWH, HEAT_RATE_BTU_PER_KWH, RATE_USD_PER_KWH
    from core.load_model import baseline_household

    house = baseline_household()
    cost = {c.name: sum(k * r for k, r in zip(c.asset_curve(house), RATE_USD_PER_KWH)) for c in CHANGES}
    flat = {c.name: sum(c.asset_curve(house)) * sum(RATE_USD_PER_KWH) / 24 for c in CHANGES}
    m = (METHODS,)
    out = {
        "factor_coal": (f"{EMISSIONS_LB_PER_MWH['COL']:,.0f}", m),
        "factor_gas": (f"{EMISSIONS_LB_PER_MWH['NG']:,.0f}", m),
        "factor_oil": (f"{EMISSIONS_LB_PER_MWH['OIL']:,.0f}", m),
        "coef_coal": (f"{CO2_LB_PER_MMBTU['COL']}", m),
        "coef_gas": (f"{CO2_LB_PER_MMBTU['NG']}", m),
        "coef_oil": (f"{CO2_LB_PER_MMBTU['OIL']}", m),
        "heat_coal": (f"{HEAT_RATE_BTU_PER_KWH['COL']:,}", m),
        "heat_gas": (f"{HEAT_RATE_BTU_PER_KWH['NG']:,}", m),
        "heat_oil": (f"{HEAT_RATE_BTU_PER_KWH['OIL']:,}", m),
        "rate_mean": (f"${sum(RATE_USD_PER_KWH) / 24:.2f}", m),
        "rate_peak": (f"${max(RATE_USD_PER_KWH):.2f}", m),
        "water_heater_bill": (f"${cost['Water heater']:.2f}", m),
        "water_heater_flat": (f"${flat['Water heater']:.2f}", m),
        "water_heater_ratio": (f"{cost['Water heater'] / flat['Water heater']:.1f}", m),
    }
    return out


def facts() -> dict[str, str]:
    """name -> the figure exactly as the docs quote it (the text a `<!--v:name-->` tag wraps)."""
    merged: dict[str, str] = {}
    for part in (forecast_facts, fuel_mix_facts, price_facts, data_facts, code_facts):
        merged.update({name: value for name, (value, _where) in part().items()})
    return merged


# ------------------------------------------------------------------------------------------- tables


def forecast_table() -> str:
    r = _csv("forecast_results.csv", index_col=[0, 1])
    rows = [
        ("Naive, same hour yesterday", "none", ("naive_lag24", "none")),
        ("Naive, same hour last week", "none", ("naive_lag168", "none")),
        ("Regression baseline", "observed", ("regression", "observed")),
        ("Regression baseline", "forecast", ("regression", "forecast")),
        ("Gradient boosting", "observed", ("gbm", "observed")),
        ("**Gradient boosting**", "**forecast**", ("gbm", "forecast")),
        ("PJM's own day-ahead forecast (reference)", "its own", ("pjm_day_ahead", "own forecast")),
    ]
    lines = [
        "| Model | Weather | MAPE % | RMSE (MW) | Peak-hours MAPE % (top 5% of hours) | 90% band coverage |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for label, weather, key in rows:
        x = r.loc[key]
        cover = "n/a" if pd.isna(x["coverage_90"]) else f"{x['coverage_90']:.2f}"
        lines.append(f"| {label} | {weather} | {x['MAPE_%']:.2f} | {x['RMSE_MW']:,.0f} | {x['peak_hours_MAPE_%']:.2f} | {cover} |")
    return "\n".join(lines)


def fuel_mix_table() -> str:
    a = _csv("fuel_mix_results.csv", index_col=0)
    rows = [
        ("Yesterday's curve (what the app showed before)", "yesterday"),
        ("Demand response, our forecast demand", "demand_response_forecast_demand"),
        ("Demand response, observed demand (best case)", "demand_response_observed_demand"),
        ("Recent typical hour (days -35 to -7)", "recent_typical"),
    ]
    lines = [
        "| Curve | MAE (lb/kWh) | MAE as % of mean | MAE when demand is >5% off yesterday | Within-day shape correlation |",
        "| --- | --- | --- | --- | --- |",
    ]
    for label, key in rows:
        x = a.loc[key]
        lines.append(
            f"| {label} | {x['MAE_lb_per_kwh']:.4f} | {x['MAE_%_of_mean']:.1f} | "
            f"{x['MAE_when_demand_5pct_off_yesterday']:.4f} | {x['within_day_corr']:.2f} |"
        )
    return "\n".join(lines)


def household_table() -> str:
    from core.load_model import baseline_household

    labels = {
        "ev_charger": ("EV charging, Level 1", "(about 20 miles)"),
        "water_heater": ("Water heater, electric tank", ""),
        "lighting": ("Lighting, LED", ""),
    }
    order = ("ev_charger", "water_heater", "lighting")
    house = {a.name: a for a in baseline_household().appliances}
    lines = [
        "| Asset | Power while running | Runs per day | Daily energy | Typical timing (naive) |",
        "| --- | --- | --- | --- | --- |",
    ]
    for name in order:
        a = house[name]
        runs = " + ".join(f"{r.hours} h {'morning' if r.start_hour < 12 else 'evening'}" for r in sorted(a.runs, key=lambda r: r.start_hour))
        timing = "; ".join(_span(r.start_hour, r.hours) if r.hours > 1 else _hours(r.start_hour) for r in sorted(a.runs, key=lambda r: r.start_hour))
        note = f" {labels[name][1]}" if labels[name][1] else ""
        lines.append(f"| {labels[name][0]} | {a.rated_kw:g} kW | {runs} | {a.daily_kwh:.1f} kWh{note} | {timing} |")
    return "\n".join(lines)


TABLES = {"forecast_table": forecast_table, "fuel_mix_table": fuel_mix_table, "household_table": household_table}


def marker(name: str) -> tuple[str, str]:
    return f"<!-- GENERATED:{name} -->", f"<!-- /GENERATED:{name} -->"


TAG = re.compile(r"<!--v:(\w+)-->(.*?)<!--/v-->", re.S)


def render(text: str) -> str:
    """`text` with every GENERATED table rebuilt and every tagged figure (`<!--v:name-->3.36<!--/v-->`) recomputed.
    A tag naming an unknown fact raises KeyError."""
    values = facts()
    text = TAG.sub(lambda m: f"<!--v:{m.group(1)}-->{values[m.group(1)]}<!--/v-->", text)
    for name, build in TABLES.items():
        start, end = marker(name)
        if start not in text or end not in text:
            continue
        pattern = re.compile(re.escape(start) + r".*?" + re.escape(end), re.S)
        text = pattern.sub(lambda _m: f"{start}\n{build()}\n{end}", text)
    return text
