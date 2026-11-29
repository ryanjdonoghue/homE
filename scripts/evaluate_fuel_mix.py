"""Score the demand -> fuel mix -> carbon model on held-out months. Run: python scripts/evaluate_fuel_mix.py
Needs demand/history/pjm_fuel_mix.csv (python scripts/download_fuel_mix.py)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd  # noqa: E402

from forecast.evaluate_fuel_mix import demand_intensity_link, evaluate_fuel_mix  # noqa: E402


def main() -> None:
    accuracy, regret, slopes, mean, spread = evaluate_fuel_mix()
    docs = Path(__file__).resolve().parents[1] / "docs"
    accuracy.to_csv(docs / "fuel_mix_results.csv", float_format="%.4f")
    regret.to_csv(docs / "fuel_mix_window_results.csv", float_format="%.4f")
    (slopes * 1000).rename("MW_per_1000MW_demand").to_csv(docs / "fuel_mix_response.csv", float_format="%.1f", index_label="fuel")
    with pd.option_context("display.width", 200, "display.float_format", "{:.3f}".format):
        print(accuracy.T, "\n\nMW of each fuel per +1,000 MW of demand:\n", (slopes * 1000).round(0).to_string(), "\n\nactual mean intensity of the window each curve would choose (lb/kWh):\n", regret)
    link = demand_intensity_link()
    link.rename("value").to_csv(docs / "fuel_mix_link.csv", float_format="%.4f", index_label="measure")
    print("\ndemand vs intensity (each hour against its own typical):\n", link.round(4).to_string())
    pd.Series({"mean_intensity_lb_per_kwh": mean, "mean_within_day_swing_lb_per_kwh": spread}, name="value").to_csv(
        docs / "fuel_mix_context.csv", float_format="%.4f", index_label="measure"
    )
    print(f"\nmean actual intensity {mean:.3f} lb/kWh; average within-day max-min swing {spread:.3f} lb/kWh")


if __name__ == "__main__":
    main()
