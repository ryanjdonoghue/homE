"""Summarise the fuel-cost price model and, if you have exported PJM prices, score it against them.

Run: python scripts/evaluate_price_model.py
Optional: put PJM Data Miner 2 hourly LMP exports (CSV) in data_private/lmp/ (git-ignored; see
forecast/evaluate_price_model.py for the expected columns). Needs demand/history/pjm_fuel_costs.csv
(python scripts/download_fuel_costs.py) and pjm_fuel_mix.csv (python scripts/download_fuel_mix.py).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd  # noqa: E402

from forecast.evaluate_price_model import compare, load_lmp, model_price, summarise  # noqa: E402


def main() -> None:
    docs = Path(__file__).resolve().parents[1] / "docs"
    model, price = model_price()
    shares = model.shares.copy()
    shares.index = [f"band_{i}_{model.edges[i] / 1000:.0f}-{model.edges[i + 1] / 1000:.0f}GW" for i in range(len(shares))]
    shares.to_csv(docs / "price_model_shares.csv", float_format="%.4f", index_label="demand_band")
    from demand.history import load_history  # noqa: E402

    summary = summarise(price, model, load_history()["demand_mw"])
    summary.to_csv(docs / "price_model_summary.csv", float_format="%.4f", index_label="measure")
    with pd.option_context("display.width", 200, "display.float_format", "{:.3f}".format):
        print("share of the next MW by demand band:\n", shares, "\n\nmodel price, test period ($/MWh):\n", summary.round(2).to_string())
    published = load_lmp()
    if published is None:
        print("\nno published prices found in data_private/lmp/, so the model is not validated yet.")
        return
    scores = compare(price, published)
    scores.to_csv(docs / "price_model_validation.csv", float_format="%.3f", index_label="measure")
    print("\nagainst published prices:\n", scores.round(3).to_string())


if __name__ == "__main__":
    main()
