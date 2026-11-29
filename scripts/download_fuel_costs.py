"""Download monthly delivered fuel costs (gas, coal, petroleum) for the PJM states from EIA.

Writes demand/history/pjm_fuel_costs.csv: one row per month, $ per million Btu, consumption-weighted over the PJM
states. Run: python scripts/download_fuel_costs.py. Needs EIA_API_KEY in .env.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from demand.fuel_costs import fetch_fuel_costs  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "demand" / "history" / "pjm_fuel_costs.csv"


def main() -> None:
    costs = fetch_fuel_costs()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    costs.to_csv(OUT, index_label="month_utc", float_format="%.3f")
    print(costs.notna().mean().round(3).to_string())
    print(f"wrote {len(costs)} months {costs.index.min():%Y-%m} -> {costs.index.max():%Y-%m} to {OUT}")


if __name__ == "__main__":
    main()
