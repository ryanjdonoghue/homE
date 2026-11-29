"""Delivered fuel costs at power plants, from EIA's monthly Electric Power Operations data.

Natural gas, coal and petroleum liquids are what set the marginal cost of PJM generation, so their prices drive the
fuel-cost price model (forecast/price_model.py). EIA reports each state's delivered cost in dollars per million Btu
(`cost-per-btu`) together with the fuel burned (`consumption-for-eg-btu`). The PJM-footprint states are combined into
one price per fuel and month, weighted by the fuel each state burned that month. Two cautions:
  * EIA publishes a withheld value as 0, not blank. A cost of 0 is treated as missing, never as a free fuel.
  * States are whole states, but PJM covers only part of Illinois, Indiana, Kentucky, Michigan, North Carolina and
    Tennessee, so the weights include some non-PJM plants.
The data lags the calendar by about two months.
"""

from __future__ import annotations

import os
from pathlib import Path

import pandas as pd
import requests
from dotenv import load_dotenv

from demand.types import ProviderError

load_dotenv()

EIA_POWER_OPS_URL = "https://api.eia.gov/v2/electricity/electric-power-operational-data/data/"
# "All or part of 13 states and the District of Columbia" (pjm.com, "Who we are").
PJM_STATES = ("DE", "DC", "IL", "IN", "KY", "MD", "MI", "NJ", "NC", "OH", "PA", "TN", "VA", "WV")
# EIA fuel ids -> the codes used by the fuel mix: natural gas, all coal products, petroleum liquids.
FUEL_IDS = {"NG": "NG", "COW": "COL", "PEL": "OIL"}
ELECTRIC_POWER_SECTOR = "98"
TIMEOUT_S = 60
COSTS_PATH = Path(__file__).parent / "history" / "pjm_fuel_costs.csv"


def load_fuel_costs(path: Path = COSTS_PATH) -> pd.DataFrame:
    """The committed monthly delivered fuel costs ($/MMBtu), columns NG, COL, OIL."""
    return pd.read_csv(path, index_col=0, parse_dates=True)


def _check_key(api_key: str | None) -> str:
    api_key = api_key or os.environ.get("EIA_API_KEY")
    if not api_key:
        raise ProviderError("EIA_API_KEY is not set")
    return api_key


def combine_states(rows: list[dict]) -> pd.DataFrame:
    """Consumption-weighted monthly cost ($/MMBtu) per fuel code, from EIA state rows. A zero or missing cost, or a
    row with no fuel burned, is left out of the average; a month with nothing left is NaN."""
    frame = pd.DataFrame(rows)
    if frame.empty:
        return pd.DataFrame(columns=list(FUEL_IDS.values()), index=pd.DatetimeIndex([], tz="UTC"))
    months = pd.period_range(frame["period"].min(), frame["period"].max(), freq="M").strftime("%Y-%m")
    frame["cost"] = pd.to_numeric(frame["cost-per-btu"], errors="coerce")
    frame["burned"] = pd.to_numeric(frame["consumption-for-eg-btu"], errors="coerce")
    frame = frame[(frame["cost"] > 0) & (frame["burned"] > 0)]
    frame["weighted"] = frame["cost"] * frame["burned"]
    grouped = frame.groupby(["period", "fueltypeid"])
    cost = (grouped["weighted"].sum() / grouped["burned"].sum()).unstack()
    cost = cost.rename(columns=FUEL_IDS).reindex(index=months, columns=list(FUEL_IDS.values()))  # every month, NaN if empty
    cost.index = pd.to_datetime(cost.index + "-01", utc=True)
    cost.index.name = None
    return cost.sort_index()


def fetch_fuel_costs(
    start: str = "2019-01",
    states: tuple[str, ...] = PJM_STATES,
    api_key: str | None = None,
    get=requests.get,
) -> pd.DataFrame:
    """Monthly delivered cost ($/MMBtu) for columns NG, COL and OIL, indexed by the first day of each month (UTC)."""
    params = {
        "api_key": _check_key(api_key),
        "frequency": "monthly",
        "data[0]": "cost-per-btu",
        "data[1]": "consumption-for-eg-btu",
        "start": start,
        "sort[0][column]": "period",
        "sort[0][direction]": "asc",
        "facets[sectorid][]": [ELECTRIC_POWER_SECTOR],
        "facets[fueltypeid][]": list(FUEL_IDS),
        "facets[location][]": list(states),
        "length": 5000,
    }
    rows: list[dict] = []
    offset = 0
    while True:
        try:
            response = get(EIA_POWER_OPS_URL, params={**params, "offset": offset}, timeout=TIMEOUT_S)
            response.raise_for_status()
            body = response.json()["response"]
            page, total = body["data"], int(body["total"])
        except (requests.RequestException, KeyError, ValueError, TypeError) as exc:
            raise ProviderError(f"EIA fuel-cost request failed: {exc}") from exc
        rows.extend(page)
        offset += len(page)
        if not page or offset >= total:
            return combine_states(rows)
