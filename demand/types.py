"""Shared types for the demand data layer."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol

import pandas as pd

Source = Literal["live", "cached", "simulated"]


class ProviderError(RuntimeError):
    """A provider could not produce data (network, auth, parse, or coverage)."""


@dataclass(frozen=True)
class Region:
    """A demand region: an EIA balancing authority plus weather points that drive it."""

    code: str
    name: str
    eia_respondent: str
    # (label, latitude, longitude); temperature is the equal-weighted mean of these points.
    weather_points: tuple[tuple[str, float, float], ...]
    timezone: str


REGIONS: dict[str, Region] = {
    "PJM": Region(
        code="PJM",
        name="PJM Interconnection (includes New Jersey)",
        eia_respondent="PJM",
        weather_points=(
            ("Newark, NJ", 40.73, -74.17),
            ("Philadelphia, PA", 39.95, -75.17),
            ("Washington, DC", 38.91, -77.04),
            ("Pittsburgh, PA", 40.44, -79.99),
            ("Columbus, OH", 39.96, -83.00),
            ("Chicago, IL", 41.88, -87.63),
        ),
        timezone="America/New_York",
    ),
}
DEFAULT_REGION = "PJM"


@dataclass
class DemandSeries:
    """Hourly series on a UTC DatetimeIndex.

    `data` has columns ``demand_mw`` (NaN where not yet observed, e.g. the future)
    and ``temp_c`` (region-mean 2 m temperature).
    """

    data: pd.DataFrame
    region: str
    source: Source
    fetched_at: datetime
    note: str = field(default="")


class DemandProvider(Protocol):
    """Anything that can supply a [start, end) hourly window of demand and temperature."""

    name: str

    def get_series(self, region: str, start: pd.Timestamp, end: pd.Timestamp) -> DemandSeries: ...
