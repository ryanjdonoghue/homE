"""Test stand-in for a live provider: replays a window of the committed PJM history snapshot."""

import pandas as pd

from demand.history import load_history
from demand.providers import _check_utc, _hours, _region
from demand.types import DemandSeries


class HistoryProvider:
    name = "history"

    def get_series(self, region: str, start: pd.Timestamp, end: pd.Timestamp) -> DemandSeries:
        _check_utc(start, end)
        _region(region)
        data = load_history()[["demand_mw", "temp_c"]].reindex(_hours(start, end))
        return DemandSeries(data, region, "live", pd.Timestamp.now(tz="UTC").to_pydatetime())
