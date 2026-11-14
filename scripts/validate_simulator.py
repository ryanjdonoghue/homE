"""Print the simulator-vs-history validation table. Run: python scripts/validate_simulator.py"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from demand.validate import run  # noqa: E402


def main() -> None:
    result = run()
    h, s = result["historical"], result["simulated"]
    print(f"mean MW              hist {h['mean']:.0f}  sim {s['mean']:.0f}  rel.err {result['mean_rel_err']:.3%}")
    print(f"peak/valley (daily)  hist {h['peak_valley_mean']:.3f}  sim {s['peak_valley_mean']:.3f}  rel.err {result['peak_valley_rel_err']:.3%}")
    for lag in (1, 24, 168):
        print(f"ACF lag {lag:<4}         hist {h['acf'][lag]:.3f}  sim {s['acf'][lag]:.3f}")
    for season, err in result["profile_rmse_relative"].items():
        print(f"daily profile RMSE ({season}, relative to season mean): {err:.4f}")
    for q in h["quantiles"]:
        print(f"quantile {q:<6}      hist {h['quantiles'][q]:.0f}  sim {s['quantiles'][q]:.0f}  rel.err {result['quantile_rel_err'][q]:.2%}")


if __name__ == "__main__":
    main()
