"""Download the PJM hourly demand + weather snapshot used to train and evaluate the forecasters.

Writes demand/history/pjm_hourly.csv (UTC) with columns:
  demand_mw   EIA observed demand (implausible values blanked)
  df_mw       PJM's own day-ahead demand forecast
  temp_c      observed temperature (ERA5 reanalysis), mean of the six PJM-area cities
  temp_fc_c   Open-Meteo's archived day-ahead (24 h lead) temperature forecast, same cities; empty where it is
              unavailable (nothing before 2021-03, and some gaps: see scripts/audit_forecast_weather.py)
Run: python scripts/download_history.py. Needs EIA_API_KEY in .env. Open-Meteo needs no key.
"""

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from demand.providers import fetch_eia_hourly, fetch_open_meteo_archive, fetch_open_meteo_previous_runs  # noqa: E402
from demand.types import REGIONS  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "demand" / "history" / "pjm_hourly.csv"
START = pd.Timestamp("2019-01-01", tz="UTC")


def clean_demand(series: pd.Series) -> pd.Series:
    """Blank implausible EIA values (NaN): outside PJM's physical range, or single-hour spikes."""
    series = series.where((series > 40_000) & (series < 190_000))
    neighbours = (series.shift(1) + series.shift(-1)) / 2
    spike = (series - neighbours).abs() / neighbours > 0.15
    return series.mask(spike)


def main() -> None:
    region = REGIONS["PJM"]
    # Archive data lags ~5 days; stop a week back so every row has weather.
    end = (pd.Timestamp.now(tz="UTC").floor("D") - pd.Timedelta(days=7))
    demand = fetch_eia_hourly(region, START, end, types=("D", "DF"))
    temp = fetch_open_meteo_archive(region, START, end)
    forecast = fetch_open_meteo_previous_runs(region, START, end)
    df = demand.join(temp, how="outer").join(forecast, how="left").reindex(pd.date_range(START, end, freq="h", inclusive="left"))
    df["demand_mw"] = clean_demand(df["demand_mw"])
    df = df.dropna(subset=["temp_c"])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(OUT, index_label="timestamp_utc", float_format="%.2f")
    print(f"{df['demand_mw'].isna().sum()} of {len(df)} hours with no valid demand")
    covered = df["temp_fc_c"].dropna()
    print(f"{len(covered)} hours with a day-ahead temperature forecast, {covered.index.min()} -> {covered.index.max()}")
    print(f"wrote {len(df)} rows {df.index.min()} -> {df.index.max()} to {OUT}")


if __name__ == "__main__":
    main()
