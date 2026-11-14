"""The forecaster the app uses: GBM fitted on all but the last year of history, with its
uncertainty band calibrated on that most recent year (so the band reflects current error
levels, including recent load growth). Refit by deleting nothing: it is rebuilt per process."""

from functools import lru_cache

import pandas as pd

from demand.simulator import load_history
from forecast.base import HISTORY_LOOKBACK_HOURS, DemandForecaster
from forecast.gbm import GradientBoostingForecaster


@lru_cache(maxsize=1)
def get_default_forecaster() -> DemandForecaster:
    history = load_history()
    cut = history.index.max().floor("D") - pd.Timedelta(days=365)
    model = GradientBoostingForecaster().fit(history.loc[history.index < cut])
    context = history.loc[history.index >= cut - pd.Timedelta(hours=HISTORY_LOOKBACK_HOURS)]
    model.calibrate(context, history.loc[history.index >= cut].index)
    return model
