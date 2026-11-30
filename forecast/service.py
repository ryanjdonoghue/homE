"""The forecaster the app uses: GBM fitted on all but the last year of history, with its
uncertainty band calibrated on that most recent year (so the band reflects current error
levels, including recent load growth). The band is calibrated on errors made with the archived day-ahead
temperature forecast, because that is the weather the live app feeds the model (the model itself is fitted
on observed temperature). Rebuilt once per process."""

from functools import lru_cache

import pandas as pd

from demand.history import load_history
from forecast.base import HISTORY_LOOKBACK_HOURS, DemandForecaster
from forecast.gbm import GradientBoostingForecaster


@lru_cache(maxsize=1)
def get_default_forecaster() -> DemandForecaster:
    history = load_history()
    cut = history.index.max().floor("D") - pd.Timedelta(days=365)
    model = GradientBoostingForecaster().fit(history.loc[history.index < cut])
    context = history.loc[history.index >= cut - pd.Timedelta(hours=HISTORY_LOOKBACK_HOURS)]
    context = context.assign(temp_c=context["temp_fc_c"])
    recent = history.loc[history.index >= cut]
    model.calibrate(context, recent.index[recent["temp_fc_c"].notna().to_numpy()])
    return model


@lru_cache(maxsize=1)
def get_default_response():
    """The demand -> fuel mix response (forecast/fuel_mix.py), fitted on all the committed history."""
    from forecast.evaluate_fuel_mix import load_fuel_mix
    from forecast.fuel_mix import DemandResponse

    history = load_history()
    return DemandResponse().fit(history["demand_mw"], load_fuel_mix().reindex(history.index))


@lru_cache(maxsize=1)
def get_default_rate_fn():
    """Forecast demand (MW), timezone -> 24 local-hour retail $/kWh: the fuel-cost price model (forecast/price_model.py),
    priced with the committed monthly fuel costs and scaled to a published tariff gap (demand/pricing.py). The reference
    swing is the median daily max-min of the model's price over the committed history."""
    from demand.fuel_costs import load_fuel_costs
    from demand.pricing import retail_rates
    from demand.types import REGIONS
    from forecast.evaluate_fuel_mix import load_fuel_mix
    from forecast.price_model import FuelCostPrice

    history = load_history()
    model = FuelCostPrice().fit(history["demand_mw"], load_fuel_mix().reindex(history.index))
    costs = load_fuel_costs()
    tz = REGIONS["PJM"].timezone
    price = model.price_usd_per_mwh(history["demand_mw"].dropna(), costs)
    day = price.index.tz_convert(tz).date
    reference_gap = float((price.groupby(day).max() - price.groupby(day).min()).median())
    return lambda demand, tz_name: retail_rates(model.price_usd_per_mwh(demand, costs), tz_name, reference_gap)
