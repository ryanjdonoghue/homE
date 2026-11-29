"""Download PJM's hourly generation by fuel (EIA-930), used to fit the demand -> fuel-mix model.

Writes demand/history/pjm_fuel_mix.csv (UTC), one column per EIA fuel code, in MW.
Run: python scripts/download_fuel_mix.py. Needs EIA_API_KEY in .env. About a hundred requests.
"""

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from demand.providers import fetch_eia_fuel_mix  # noqa: E402
from demand.types import REGIONS  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "demand" / "history" / "pjm_fuel_mix.csv"
START = pd.Timestamp("2019-01-01", tz="UTC")


def main() -> None:
    end = pd.Timestamp.now(tz="UTC").floor("D") - pd.Timedelta(days=7)  # same cut-off as the demand snapshot
    mix = fetch_eia_fuel_mix(REGIONS["PJM"], START, end)
    mix = mix.reindex(pd.date_range(START, end, freq="h", inclusive="left"))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    mix.to_csv(OUT, index_label="timestamp_utc", float_format="%.1f")
    print(mix.notna().mean().round(3).to_string())
    print(f"wrote {len(mix)} rows {mix.index.min()} -> {mix.index.max()} to {OUT}")


if __name__ == "__main__":
    main()
