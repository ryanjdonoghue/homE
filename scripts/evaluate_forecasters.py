"""Run the time-split forecaster comparison. Run: python scripts/evaluate_forecasters.py"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd  # noqa: E402

from forecast.evaluate import evaluate, yearly_bias  # noqa: E402


def main() -> None:
    table = evaluate()
    out = Path(__file__).resolve().parents[1] / "docs" / "forecast_results.csv"
    table.to_csv(out, float_format="%.4f")  # index: model, weather
    with pd.option_context("display.width", 200, "display.float_format", "{:.2f}".format):
        print(table)
    print(f"wrote {out}")
    bias = yearly_bias()
    bias.to_csv(out.with_name("forecast_bias_by_year.csv"), float_format="%.4f", index_label="year")
    print("\nGBM mean log error by year (forecast weather), %:\n" + bias.round(2).to_string())


if __name__ == "__main__":
    main()
