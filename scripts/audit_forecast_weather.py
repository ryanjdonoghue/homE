"""Audit Open-Meteo's archived day-ahead temperature forecasts: how complete they are and how far off.

Run: python scripts/audit_forecast_weather.py        (needs the network; no API key)
Writes docs/forecast_weather_audit.csv (one row per month) and prints the tables cited in docs/METHODS.md.

The forecast is `temperature_2m_previous_day1` (a fixed 24 h lead), averaged over the six PJM-area cities. An hour
counts as covered only if all six cities have a value. Errors are compared with two references: the observed
temperature in the committed history (`temp_c`) and the same source's own analysis (`temperature_2m`).
"""

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from demand.history import load_history  # noqa: E402
from demand.providers import fetch_open_meteo_previous_runs  # noqa: E402
from demand.types import REGIONS  # noqa: E402

START = pd.Timestamp("2019-01-01", tz="UTC")
FULL_MONTH = 99.0  # a month counts as "fully covered" at this % of hours or more
OUT = Path(__file__).resolve().parents[1] / "docs" / "forecast_weather_audit.csv"


def monthly_table(fc: pd.Series, an: pd.Series, obs: pd.Series) -> pd.DataFrame:
    """Coverage and error by calendar month (UTC)."""
    frame = pd.DataFrame({"fc": fc, "an": an, "obs": obs})
    month = frame.index.tz_localize(None).to_period("M")
    rows = frame.assign(covered=frame["fc"].notna(), month=month).groupby("month")
    out = pd.DataFrame({"hours": rows.size(), "covered_hours": rows["covered"].sum()})
    out["coverage_%"] = 100 * out["covered_hours"] / out["hours"]
    both = frame.dropna(subset=["fc", "an"]).assign(month=lambda d: d.index.tz_localize(None).to_period("M"))
    out["mae_fc_vs_analysis_C"] = (both["fc"] - both["an"]).abs().groupby(both["month"]).mean()
    out["bias_fc_vs_analysis_C"] = (both["fc"] - both["an"]).groupby(both["month"]).mean()
    seen = frame.dropna(subset=["fc", "obs"]).assign(month=lambda d: d.index.tz_localize(None).to_period("M"))
    out["mae_fc_vs_observed_C"] = (seen["fc"] - seen["obs"]).abs().groupby(seen["month"]).mean()
    return out


def main() -> None:
    region = REGIONS["PJM"]
    end = pd.Timestamp.now(tz="UTC").floor("D")
    fc = fetch_open_meteo_previous_runs(region, START, end)["temp_fc_c"]
    an = fetch_open_meteo_previous_runs(region, START, end, variable="temperature_2m", name="temp_an_c")["temp_an_c"]
    obs = load_history()["temp_c"].reindex(fc.index)
    months = monthly_table(fc, an, obs)
    months.round(3).to_csv(OUT, index_label="month")

    full = months[months["coverage_%"] >= FULL_MONTH]
    print("== coverage by year (% of hours with all six cities)")
    by_year = months.groupby(months.index.year)[["hours", "covered_hours"]].sum()
    print((100 * by_year["covered_hours"] / by_year["hours"]).round(1).to_frame("coverage_%").T.to_string())
    print(f"\n== months below {FULL_MONTH:g}% (of {len(months)})")
    partial = months[(months["coverage_%"] < FULL_MONTH) & (months["covered_hours"] > 0)]
    print(partial[["hours", "coverage_%"]].round(1).to_string() if len(partial) else "none")
    first = full.index.min()
    print(f"\nfirst month at >= {FULL_MONTH:g}%: {first}; fully covered months: {len(full)} of {len(months)}")

    print("\n== forecast error by year (months with data), degrees C")
    both = pd.DataFrame({"fc": fc, "an": an, "obs": obs}).dropna()
    both = both[both.index.tz_localize(None).to_period("M").isin(full.index)]
    err = pd.DataFrame(
        {
            "MAE vs analysis": (both["fc"] - both["an"]).abs(),
            "bias vs analysis": both["fc"] - both["an"],
            "MAE vs observed": (both["fc"] - both["obs"]).abs(),
            "analysis vs observed MAE": (both["an"] - both["obs"]).abs(),
        }
    )
    print(err.groupby(both.index.year).mean().round(2).T.to_string())
    print(f"\nhourly |forecast - analysis|: 95th percentile {err['MAE vs analysis'].quantile(0.95):.1f} C, max {err['MAE vs analysis'].max():.1f} C")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
