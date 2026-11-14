"""Run the time-split forecaster comparison. Run: python scripts/evaluate_forecasters.py"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd  # noqa: E402

from forecast.evaluate import evaluate  # noqa: E402


def main() -> None:
    table = evaluate()
    out = Path(__file__).resolve().parents[1] / "docs" / "forecast_results.csv"
    table.to_csv(out, float_format="%.3f")
    with pd.option_context("display.width", 200, "display.float_format", "{:.2f}".format):
        print(table)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
