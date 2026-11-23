"""The committed PJM hourly snapshot (demand, PJM's day-ahead forecast, temperature) used to train the forecasters."""

from pathlib import Path

import pandas as pd

HISTORY_PATH = Path(__file__).parent / "history" / "pjm_hourly.csv"


def load_history(path: Path = HISTORY_PATH) -> pd.DataFrame:
    return pd.read_csv(path, index_col=0, parse_dates=True)
