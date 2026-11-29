# Methods, validation, and limitations

This documents how homE v3 models grid demand, what data it uses, how well the models work, and
what they cannot do. Tables and quoted results are produced by the scripts named in each section and checked by
`tests/test_docs_numbers.py` (see `scripts/docs_facts.py`); `python scripts/regenerate_all.py` rebuilds them. A
figure from a one-off run is marked as such.

## 1. Data sources

All checked against current documentation or live responses on 2026-11-03.

| Source | Used for | Auth / limits / terms (as found) |
| --- | --- | --- |
| EIA Open Data v2, route `electricity/rto/region-data` | Hourly PJM demand (`D`) and PJM's own day-ahead demand forecast (`DF`), 2019 onward, UTC periods | Free API key (`EIA_API_KEY`). JSON responses capped at 5,000 rows (paginate with `offset`/`length`). Docs give no numeric rate limit, only that excessive use suspends a key temporarily. Subject to EIA's reuse policy. |
| Open-Meteo forecast and archive APIs | Hourly 2 m temperature (recent + 16-day forecast; ERA5-based history) | No key. Free tier is **non-commercial only**, CC-BY 4.0 (**attribution required**), 600 calls/min, 5,000/h, <10,000/day per IP. The archive lags about 5 days. |
| Open-Meteo Previous Runs API (<https://open-meteo.com/en/docs/previous-runs-api>) | Archived day-ahead temperature forecasts (`temperature_2m_previous_day1`: "the value predicted 24 hours before valid time") | Same terms as above. Default `best_match` model, which the docs do not specify. Most models are archived only from January 2024, GFS temperature from March 2021. |
| EIA `fuel-type-data` | Hourly generation mix (existing code) | Same EIA key. |

Attribution: weather data by [Open-Meteo.com](https://open-meteo.com/) (CC-BY 4.0); demand and fuel mix from the U.S. Energy Information Administration.

**Region.** PJM Interconnection, which includes New Jersey. Weather is the equal-weighted mean of six
PJM-area points (Newark, Philadelphia, Washington DC, Pittsburgh, Columbus, Chicago). This is an
assumption chosen because RTO-wide load responds to RTO-wide weather; it is not population- or
load-weighted. Zonal (NJ-only) demand is not modelled.

**Fuel-mix snapshot.** `demand/history/pjm_fuel_mix.csv` (2019-01-01 to <!--v:mix_end-->2026-11-21<!--/v-->, UTC, <!--v:mix_rows-->69,168<!--/v--> hourly rows, one column per EIA fuel code, MW). It is EIA-930 data, the same series the app reads live.

**Training snapshot.** `demand/history/pjm_hourly.csv` (2019-01-01 to <!--v:hourly_end-->2026-11-20<!--/v-->, UTC, <!--v:hourly_rows-->69,144<!--/v--> hourly rows)
is committed so the forecasters and tests work offline. Regenerate with `python scripts/download_history.py`.
Columns: observed demand, PJM's day-ahead demand forecast, observed temperature (`temp_c`, ERA5) and the
archived day-ahead temperature forecast (`temp_fc_c`, see below). EIA values outside 40-190 GW or isolated
one-hour spikes (>15% from the average of neighbors) are blanked as data errors (<!--v:hourly_invalid-->138<!--/v--> of <!--v:hourly_rows-->69,144<!--/v--> hours); the raw
feed contained values near 2 billion MW. Refreshing the file on 2026-11-28 changed none of the 68,568 existing
rows (demand, PJM forecast and temperature all identical) and added 576 new hours.

**Day-ahead temperature forecast archive (audited 2026-11-28; `python scripts/audit_forecast_weather.py`,
monthly detail in `docs/forecast_weather_audit.csv`).** An hour has `temp_fc_c` only if all six cities have a
forecast. Coverage by year: 2019 0%, 2020 0%, 2021 <!--v:audit_coverage_2021-->77.5%<!--/v--> (first full month 2021-04), 2022 100%, 2023 <!--v:audit_coverage_2023-->99.5%<!--/v-->,
2024 <!--v:audit_coverage_2024-->94.9%<!--/v-->, 2025 100%, 2026 100%. Gaps: 2021-03 (26%), 2023-12 (93.5%) and 2024-01 (40%). <!--v:audit_months_covered-->66<!--/v--> of <!--v:audit_months_total-->95<!--/v--> months are at
least 99% covered, and all of 2025 onward is. The forecast's mean absolute difference from the same source's own
analysis is 0.85-0.97 C per year (95th percentile of hourly differences 2.4 C, maximum 6.0 C), worst in November
(1.2 C) and best in summer (0.7 C). Its bias moves from about +0.15 to +0.3 C in 2021-2023 to about -0.4 C in
2024-2026, a change we read as the underlying source changing around the time most models start being archived
(January 2024). That is an inference, not something Open-Meteo states, and it is why the forecast-weather
evaluation uses only 2024-02 onward. The analysis itself differs from the observed `temp_c` by 0.57-0.77 C per
year, so the observed and forecast temperatures are different products, not two views of one.

## 2. Forecasting methods

Interface: `DemandForecaster.predict(region, start, horizon_hours)` returns a point estimate and a
90% band, up to 168 hours ahead (`forecast/base.py`).

* **Naive references** (`forecast/naive.py`): same hour yesterday (lag 24 h) and last week (lag 168 h).
* **Regression baseline** (`forecast/baseline.py`): `log(demand)` on an hour x day-type profile
  (weekday / Saturday / Sunday-or-federal-holiday), annual harmonics, a linear trend, and heating/
  cooling degree terms (balance point 18 C) by time of day, squared, and 24-hour-smoothed. This is the
  standard regression-with-weather approach to short-term load forecasting (Hong, Pinson & Fan 2014
  used a comparable regression as the GEFCom2012 benchmark; Hong & Fan 2016 review it).
* **Gradient boosting** (`forecast/gbm.py`): scikit-learn `HistGradientBoostingRegressor` on calendar,
  temperature features and demand at lags 168/336/504 h. Lags are >= 168 h so that no feature
  uses information unavailable at forecast time for any horizon up to a week. This is a histogram-based
  boosted-tree model in the family of Friedman (2001) and LightGBM (Ke et al. 2017).
* **Uncertainty** (`forecast/base.py`): split-conformal-style empirical quantiles of the log error per
  local hour of day, computed on a calibration year that follows the training data
  (Vovk, Gammerman & Shafer 2005). It is distribution-free but assumes future errors resemble the
  calibration period's.

### Validation protocol and results

Time-based split, never random: **train** 2019-2023 (observed temperature), **calibrate** 2024-02-01 to
2024-12-31, **test** 2025-01-01 to <!--v:hourly_end-->2026-11-20<!--/v--> (<!--v:forecast_test_hours-->16,463<!--/v--> hours where every model, the actual and the forecast
temperature are available; every test month is fully covered by the forecast archive). Run:
`python scripts/evaluate_forecasters.py` (writes `docs/forecast_results.csv`).

Each weather-using model is scored twice. **Observed** weather hands it the temperature that actually
happened (an optimistic bound, since nobody has that in advance). **Forecast** weather hands it the archived
24-hour-ahead forecast, which is what the live app has and the fair comparison with PJM's own forecast. The
uncertainty band is calibrated under the same weather it is scored with.

<!-- GENERATED:forecast_table -->
| Model | Weather | MAPE % | RMSE (MW) | Peak-hours MAPE % (top 5% of hours) | 90% band coverage |
| --- | --- | --- | --- | --- | --- |
| Naive, same hour yesterday | none | 4.99 | 6,544 | 5.15 | 0.90 |
| Naive, same hour last week | none | 8.57 | 11,778 | 12.58 | 0.90 |
| Regression baseline | observed | 4.25 | 5,170 | 4.78 | 0.78 |
| Regression baseline | forecast | 4.41 | 5,569 | 5.55 | 0.81 |
| Gradient boosting | observed | 3.25 | 4,124 | 4.20 | 0.72 |
| **Gradient boosting** | **forecast** | 3.36 | 4,306 | 3.89 | 0.69 |
| PJM's own day-ahead forecast (reference) | its own | 3.48 | 4,243 | 3.25 | n/a |
<!-- /GENERATED:forecast_table -->

How to read this honestly:

1. Both models beat both naive baselines on MAPE and RMSE, with either kind of weather.
2. **The like-for-like row is gradient boosting with forecast weather.** It scores <!--v:gbm_forecast_mape-->3.36<!--/v-->% against PJM's <!--v:pjm_mape-->3.48<!--/v-->%,
   a narrow margin on one test period, and PJM's RMSE is slightly lower (<!--v:pjm_rmse-->4,243<!--/v--> vs <!--v:gbm_forecast_rmse-->4,306<!--/v--> MW). Using forecast
   instead of observed temperature costs the GBM about <!--v:gbm_weather_cost-->0.1<!--/v--> point of MAPE (the regression about <!--v:regression_weather_cost-->0.15<!--/v-->).
   The forecast temperature is the six-city mean from one weather model, so it is not necessarily what PJM
   used. PJM is clearly better in the peak hours (<!--v:pjm_peak_mape-->3.25<!--/v-->% vs <!--v:gbm_forecast_peak_mape-->3.89<!--/v-->%), which matter most for this app.
3. The naive lag-24 baseline is slightly generous to naive: a true day-ahead forecast would not
   know the earlier part of "yesterday" at issue time.
4. **The 90% band under-covers** (<!--v:coverage_range-->0.69-0.81<!--/v--> for the models, against a 0.90 target). Cause: demand drifted
   upward relative to the GBM. Its mean log error (forecast weather, `yearly_bias()` in `forecast/evaluate.py`)
   was <!--v:bias_2024-->-1.38%<!--/v--> in 2024 (the calibration year, February on), <!--v:bias_2025-->+0.88%<!--/v--> in 2025 and <!--v:bias_2026-->+3.24%<!--/v--> in 2026 (actual
   above predicted). That is consistent with recent load growth in PJM, but I did not verify the cause. Trees
   cannot extrapolate a trend. The app's production model (`forecast/service.py`) trains on all but the most
   recent year and calibrates the band on that most recent year (with forecast weather), so its band
   reflects current error levels; that setup is not itself scored here.
5. The training period includes 2020 (pandemic demand shift) without special handling.
6. No hyper-parameter search was done; defaults were chosen once and not tuned on the test set.

### Demand, fuel mix and carbon

The carbon signal should respond to demand, so it is modelled, then scored on held-out months
(`forecast/fuel_mix.py`, `forecast/evaluate_fuel_mix.py`; run `python scripts/evaluate_fuel_mix.py`, which writes
`docs/fuel_mix_results.csv`, `docs/fuel_mix_window_results.csv`, `docs/fuel_mix_response.csv` and `docs/fuel_mix_link.csv`).

**Data.** PJM's hourly generation by fuel from EIA-930 (`fuel-type-data`, respondent PJM), 2019-01-01 to <!--v:mix_end-->2026-11-21<!--/v-->,
<!--v:mix_rows-->69,168<!--/v--> hours, in `demand/history/pjm_fuel_mix.csv` (`python scripts/download_fuel_mix.py`). Every fuel has values
in 99.8% of hours. PJM reports eight codes: coal, natural gas, nuclear, petroleum, other, solar, hydro and wind.

**Finding 1: demand and carbon intensity move together.** Comparing each hour with its own typical value (same hour,
same month, same year), intensity is higher when demand is higher: correlation <!--v:link_corr-->0.75<!--/v-->, and about +<!--v:link_slope_all-->0.053<!--/v--> lb/kWh for
every +10% demand (+<!--v:link_slope_winter-->0.065<!--/v--> in winter, <!--v:link_slope_other_seasons-->+0.047 to +0.050<!--/v--> in spring, summer and fall). The 5% busiest hours average
<!--v:busiest_intensity-->0.928<!--/v--> lb/kWh against <!--v:all_hours_intensity-->0.789<!--/v--> overall. This was an exploratory check on 2019-2026 data, not a held-out test (`docs/fuel_mix_link.csv`).

**Finding 2: the extra supply comes from gas and coal.** The model has one learned number per fuel, the slope of its
24-hour change in generation on the 24-hour change in demand, fitted on 2019-2023. For each extra 1,000 MW of demand
PJM supplied about <!--v:slope_gas-->539<!--/v--> MW more gas, <!--v:slope_coal-->277<!--/v--> MW more coal, <!--v:slope_hydro-->44<!--/v--> hydro, <!--v:slope_other-->25<!--/v--> other, <!--v:slope_oil-->13<!--/v--> petroleum, and about zero nuclear,
solar and wind (total <!--v:slope_total-->897<!--/v--> MW; the remainder is not attributable to a PJM fuel, for example net imports). It is an
empirical merit order, not a dispatch simulation.

**The model.** Predicted fuel(t) = fuel(t - 24 h) + slope x (demand(t) - demand(t - 24 h)); intensity then comes from
the predicted mix using the cited factors above. Yesterday's observed mix is the starting point because it carries
the wind, solar, outage and fuel-price state of the grid, which demand does not reveal. The model applies to hours
whose t - 24 h has been observed, i.e. today's curve. It was tried against a gradient-boosted model per fuel using
demand and calendar alone. In a one-off run (the code is no longer in the repo, so this figure is not regenerated) it
was worse than yesterday's curve, MAE 0.071 against 0.038 lb/kWh, mostly from drift in the generation mix, so the
simpler form was adopted.

**Test.** Fit 2019-2023, test 2025-01-01 to <!--v:mix_end-->2026-11-21<!--/v--> (<!--v:fuel_mix_test_hours-->16,532<!--/v--> hours where every curve has a value; 2024 is not scored).

<!-- GENERATED:fuel_mix_table -->
| Curve | MAE (lb/kWh) | MAE as % of mean | MAE when demand is >5% off yesterday | Within-day shape correlation |
| --- | --- | --- | --- | --- |
| Yesterday's curve (what the app showed before) | 0.0383 | 5.0 | 0.0479 | 0.68 |
| Demand response, our forecast demand | 0.0347 | 4.5 | 0.0360 | 0.72 |
| Demand response, observed demand (best case) | 0.0311 | 4.1 | 0.0324 | 0.76 |
| Recent typical hour (days -35 to -7) | 0.0721 | 9.4 | 0.0721 | 0.75 |
<!-- /GENERATED:fuel_mix_table -->

With our own demand forecast the error is about <!--v:fuel_mix_gain_overall-->9%<!--/v--> lower than yesterday's curve overall and about <!--v:fuel_mix_gain_shifted-->25%<!--/v--> lower on hours
where demand is more than 5% different from yesterday, which is where persistence cannot know what is coming. The mean
test-period intensity is <!--v:mean_intensity-->0.765<!--/v--> lb/kWh, and the average within-day high-to-low swing is <!--v:intensity_swing-->0.127<!--/v--> lb/kWh (<!--v:intensity_swing_pct-->17%<!--/v-->).

**What this does and does not show.** Choosing the lowest-intensity window of a given length in a local day from
each curve and then looking at the intensity that window actually had (4-hour window, lb/kWh): the demand-response
curve with forecast demand <!--v:window_model-->0.728<!--/v-->, yesterday <!--v:window_yesterday-->0.728<!--/v-->, best possible <!--v:window_best-->0.714<!--/v-->, a fixed 6 pm start <!--v:window_fixed-->0.788<!--/v-->. So all the curves
find nearly the same windows, and picking a clean window instead of a fixed evening start lowers a 4-hour load's
average intensity by about <!--v:window_gain-->8%<!--/v--> (the best possible is <!--v:window_gain_best-->9%<!--/v-->). The demand response does not improve window choice over
yesterday's curve; it improves the level and shape of the predicted curve, and, unlike yesterday's curve, it reacts
to a forecast busy or quiet day. Limits: average, not marginal, emissions; stack emissions only; the slopes are
averages over all hours and seasons; the demand forecast's error passes straight through.

### Fuel-cost price model

Price should respond to demand, and to what each fuel costs, so it is estimated from both (`forecast/price_model.py`,
`forecast/evaluate_price_model.py`; run `python scripts/evaluate_price_model.py`, which writes
`docs/price_model_shares.csv` and `docs/price_model_summary.csv`).

**Idea.** In a merit-order market the price follows the cost of the generators at the margin, and which fuels are at
the margin depends on how high demand is. The model measures that instead of assuming a supply curve:
1. *Who supplies the next MW, by demand level.* Demand is split into seven bands (quantiles of 2019-2023). Within each
   band, each fuel's slope of 24-hour generation change on 24-hour demand change (the same measurement as above) gives
   its share of the next MW. From the lowest band to the highest: <!--v:share_gas-->gas 66% to 56%<!--/v-->, <!--v:share_coal-->coal between 27% and 34%<!--/v-->, <!--v:share_oil-->petroleum 0.3% to 6%<!--/v-->. Petroleum peakers appear only when demand is high.
2. *What each fuel costs per MWh.* Delivered fuel cost at power plants in the PJM states ($/MMBtu, EIA Electric
   Power Operations, `demand/fuel_costs.py`, `demand/history/pjm_fuel_costs.csv`, <!--v:fuel_cost_span-->2019-01 to 2026-09<!--/v-->) times EIA's
   average heat rate (MMBtu/MWh, Table 8.1 above). The 14 PJM-footprint states are combined, weighted by the fuel
   each burned; EIA's `0` for withheld values is treated as missing, not as a free fuel; the data lags about two months,
   and a month newer than the last one published uses the last one.

Price ($/MWh) = sum over gas, coal and petroleum of (share of the next MW) x (fuel cost per MWh). Hydro, wind, solar,
nuclear and "other" take a share at zero fuel cost, which pulls the price down.

**What it says (test period 2025-01 to 2026-11, observed demand, `docs/price_model_summary.csv`).** Mean <!--v:price_mean-->$29<!--/v-->/MWh;
10th/50th/90th/99th percentiles <!--v:price_percentiles-->$22/$25/$40/$69<!--/v-->; it rises with demand (<!--v:price_lowest_band-->$23<!--/v--> in the lowest-demand fifth of hours to <!--v:price_highest_band-->$40<!--/v-->
in the top 3% of hours) and is highest in winter when gas is dearest (January <!--v:price_january-->$56<!--/v-->, May <!--v:price_may-->$23<!--/v-->). The within-day high-to-low range
averages <!--v:price_day_range-->$4<!--/v-->/MWh, about <!--v:price_day_range_pct-->14%<!--/v--> of the mean.

**What it leaves out.** Variable operating and maintenance cost, start-up and no-load cost, congestion and losses,
scarcity pricing and capacity or ancillary charges. It is an estimate of the *energy cost*, not a market price. Gas is
the monthly delivered average for the PJM states, not a regional hub price, so winter gas spikes in constrained
parts of PJM are understated. Because it leaves these out and the within-day range is small, it should understate real
prices at the peak. Whether it does is what the validation below measures.

**Validation (not yet run).** Scored against PJM's own published hourly prices from a manual export of Data Miner 2
(Real-Time or Day-Ahead Hourly LMPs, the PJM system-wide node), saved as CSV in `data_private/lmp/`, which is git-ignored
because PJM limits redistribution. Scores: correlation of level, correlation of the within-day shape, the slope of
published on model price (1 means the right scale), and bias. The comparison that matters is shape and demand response:
a constant added to every hour changes no one's savings.

## 3. Real-time layer

`demand/providers.py`: `LiveProvider` (EIA + Open-Meteo) is tried on every request, with a disk cache as a
fallback only: if live data fails, a cached copy up to 24 h old is used and labelled "Cached". If live data
and the cache are both unavailable, `ResilientProvider` raises `ProviderError` and the pages show an error or
fall back to the static price table. The app never invents demand (`tests/test_providers.py`, network mocked).

"Live" means the latest completed hour EIA has published, which was about 1 h 14 min behind the clock when
checked on 2026-11-28 (a single measurement; expect 1 to 2 hours). PJM's **fuel mix** is published far later: on the same
day its latest complete hour was about 21 hours behind the clock (04:00 UTC when it was 01:00 UTC the next day), so
no hour of the current local day had an observed mix. That is why today's carbon curve is modelled from yesterday's
mix and the demand forecast (see "Demand, fuel mix and carbon"), and why the page reports how many of its hours
were observed. The app refreshes demand, fuel mix and
weather at most once an hour (`REFRESH_SECONDS` in `ui/ui_common.py`). Weather for the hours being predicted
is Open-Meteo's forecast; past hours are its recent analysis.

## 4. From demand to the app's price and stress signals

* **Price curve** (`demand/pricing.py`): hours are ranked by forecast demand and assigned the
  previously static illustrative TOU table's prices in the same rank order. Levels (min, max, mean) are
  unchanged, but the expensive hours move with forecast demand. This is a stylized retail analogue of the
  link between load and price, not a tariff or wholesale-price forecast. Wholesale (LMP) prices
  were not used.
* **One hourly context** (`core/hourly_context.py`): the Plan page, the Money view and the electron page all
  read the same day of demand, prices and carbon intensity, so a schedule costs the same on each. The Money
  view differs from the Plan page only in presentation (it shows the Cheapest option alone). Where data is
  missing the context names the stand-in it used (reference table instead of demand-shaped rates; for carbon, the
  last 24 hours' observed mix instead of the modelled curve, or an illustrative curve instead of the fuel mix), and
  the pages show that line.
* **Carbon timing**: EIA fuel-mix periods are UTC. They are converted to the region's local hour
  (America/New_York) before the 24-hour curve is built; an earlier version used the UTC hour as the local hour,
  which shifted every carbon curve by four to five hours (`core/grid_data.py`, `tests/test_grid_data.py`).
* **Grid stress** (`demand/stress.py`): current demand against the 75th / 90th percentile of
  historical demand in the same season (month +-1): normal / elevated / strained. It is a simple, documented
  rule, not an operator's emergency status (PJM's own alerts are not used).
* **Avoided peak** (`ShiftEffect`): household kW reduction averaged over the day's four highest
  forecast-demand hours. The "if 100,000 homes" line is plain multiplication and labelled as a what-if.
* **Carbon**: the generation-weighted average CO2 intensity of PJM's own hourly fuel mix (EIA `fuel-type-data`,
  respondent PJM). Today's curve is observed for hours already past and modelled for the rest from yesterday's
  mix and today's forecast demand (see "Demand, fuel mix and carbon" above), **not marginal emissions**; I know of no free marginal-emissions feed
  that I verified. Per-fuel factors are EIA's published CO2 coefficients times EIA's 2025 average heat rates:
  coal <!--v:coef_coal-->211.63<!--/v--> lb/MMBtu x <!--v:heat_coal-->10,647<!--/v--> Btu/kWh = <!--v:factor_coal-->2,253<!--/v--> lb/MWh; natural gas <!--v:coef_gas-->116.65<!--/v--> x <!--v:heat_gas-->7,781<!--/v--> = <!--v:factor_gas-->908<!--/v-->; petroleum (distillate)
  <!--v:coef_oil-->163.45<!--/v--> x <!--v:heat_oil-->10,969<!--/v--> = <!--v:factor_oil-->1,793<!--/v-->; nuclear, hydro, wind, solar and solar/wind with batteries 0. These are stack emissions
  only, not lifecycle. Sources: [EIA CO2 coefficients](https://www.eia.gov/environment/emissions/co2_vol_mass.php)
  (EPA inventory, 2022 data), [EIA Electric Power Annual Table 8.1](https://www.eia.gov/electricity/annual/html/epa_08_01.html).
  "Other", geothermal, unknown and storage codes have no factor in those sources (storage re-sells energy that was
  already counted), so they are left out of the average, not guessed at; the app reports their share (about 3.5% in
  PJM on 2026-11-28). If the fuel
  mix cannot be fetched, an illustrative curve that rises with demand (0.75-1.05 lb/kWh) is used and labelled.

### Household model

The modelled home has three appliances. Each is described by what it needs, not by an hourly curve:
`rated_kw` (the power it draws while running, constant) and its daily routines (how many hours, and a typical
start time). The hourly load is rated power in the hours a routine runs. The user chooses only *when* a routine
starts; its length and the appliance's power are fixed, so energy is rated power x hours and moving a routine
never creates or removes kWh. (`core/load_model.py`, `core/home_changes.py`; `tests/test_optimize.py` pins the
daily energy below.)

<!-- GENERATED:household_table -->
| Asset | Power while running | Runs per day | Daily energy | Typical timing (naive) |
| --- | --- | --- | --- | --- |
| EV charging, Level 1 | 1.4 kW | 4 h evening | 5.6 kWh (about 20 miles) | 6 PM to 10 PM |
| Water heater, electric tank | 4.5 kW | 1 h morning + 2 h evening | 13.5 kWh | 6 AM; 6 PM to 8 PM |
| Lighting, LED | 0.3 kW | 2 h morning + 4 h evening | 1.8 kWh | 6 AM to 8 AM; 6 PM to 10 PM |
<!-- /GENERATED:household_table -->

What each number rests on (sources read on 2026-11-28):

* **EV, 1.4 kW.** DOE's Alternative Fuels Data Center lists Level 1 as 120 V, about 5 miles of range per hour at
  an assumed 1.9 kW (<https://afdc.energy.gov/fuels/electricity-stations>); a DOE cost report puts Level 1 at
  12-16 A continuous, which is 1.4-1.9 kW (the multiplication is ours). We use the low end. *Verified* for the
  rating. The 20-mile day is an assumption, not a statistic.
* **Water heater, 4.5 kW and 13.5 kWh.** A 4,500 W, 240 V element is the standard residential size, one element
  running at a time. *Weakly sourced*: retailer and trade pages (e.g. <https://www.dalmatianplumbing.com/blog/what-size-breaker-is-best-for-my-water-heater>),
  not a DOE document. The energy checks against DOE's test method (about 55 gallons a day) and ENERGY STAR's
  analysis, where a 50-gallon electric-resistance tank uses 4,622 kWh a year, about 12.7 kWh a day
  (<https://www.energystar.gov/sites/default/files/asset/document/WaterHeaterAnalysis_Final_0.pdf>). We use 3
  whole hours (13.5 kWh), 7% above that, because runs are whole hours.
* **Lighting, 0.3 kW and 1.8 kWh.** EIA's 2020 survey puts lighting at about 6% of home electricity, 81 billion kWh
  (<https://www.eia.gov/tools/faqs/faq.php?id=99&t=3>). Divided by about 123 million households (a count we did
  not verify) that is roughly 650 kWh a year, or 1.8 kWh a day. EIA's 2015 figure was 1,105 kWh. The EIA page gives
  no per-household or hours-of-use figure, so 0.3 kW for 6 hours is chosen to reproduce 1.8 kWh. *Derived.*

Caveats. The typical start times are illustrations, not measured behaviour. Lighting is the least shiftable of the
three, since when you need light follows darkness and when people are home. The whole-house load has no other
appliances. The illustrative rate table averages <!--v:rate_mean-->$0.20<!--/v-->/kWh and peaks at <!--v:rate_peak-->$0.38<!--/v-->, and the naive water-heater routine
falls largely in peak hours, so its naive bill (<!--v:water_heater_bill-->$4.05<!--/v--> a day) is about <!--v:water_heater_ratio-->1.5<!--/v--> times what the same energy costs at the
table's flat average (<!--v:water_heater_flat-->$2.71<!--/v-->). Read dollar figures as relative effects, not absolute bills.

## 5. Conservation UI choices

* "Follow the electron" is HTML/CSS only (no scripts): dot count and speed scale with demand;
  the peaker chip lights up when the grid is elevated or strained. It stacks vertically below 640 px and
  freezes into a static diagram under `prefers-reduced-motion`.
* Palette: Okabe-Ito color-blind-safe colors; state is always also given in text (level names, line
  styles, labels), never color alone. I did not run an automated accessibility audit or test with
  assistive technology.
* Progress (`progress.py`): self-logged plans, stored locally in `progress.json`. They are modelled
  effects, not metered savings; the UI says so. Streaks count consecutive goal-meeting days.

## 6. References

Cited only where I am confident the work exists; details marked *verify* should be checked
before formal use.

* Hong, T. & Fan, S. (2016). Probabilistic electric load forecasting: A tutorial review. *International Journal of Forecasting* 32(3), 914-938.
* Hong, T., Pinson, P. & Fan, S. (2014). Global Energy Forecasting Competition 2012. *International Journal of Forecasting* 30(2), 357-363.
* Hong, T., Pinson, P., Fan, S., Zareipour, H., Troccoli, A. & Hyndman, R. J. (2016). Probabilistic energy forecasting: Global Energy Forecasting Competition 2014 and beyond. *International Journal of Forecasting* 32(3), 896-913.
* Hippert, H. S., Pedreira, C. E. & Souza, R. C. (2001). Neural networks for short-term load forecasting: a review and evaluation. *IEEE Transactions on Power Systems* 16(1), 44-55.
* Taylor, J. W. (2003). Short-term electricity demand forecasting using double seasonal exponential smoothing. *Journal of the Operational Research Society* 54, 799-805. (*verify* page range; cited as the seasonal-model alternative that was not implemented.)
* Friedman, J. H. (2001). Greedy function approximation: a gradient boosting machine. *Annals of Statistics* 29(5), 1189-1232.
* Ke, G. et al. (2017). LightGBM: a highly efficient gradient boosting decision tree. *NeurIPS 30*.
* Vovk, V., Gammerman, A. & Shafer, G. (2005). *Algorithmic Learning in a Random World*. Springer.
* Hersbach, H. et al. (2020). The ERA5 global reanalysis. *Quarterly Journal of the Royal Meteorological Society* 146, 1999-2049. (*verify* pages.)
* Siler-Evans, K., Azevedo, I. L. & Morgan, M. G. (2012). Marginal emissions factors for the U.S. electricity system. *Environmental Science & Technology* 46(9), 4742-4748. (*verify* pages; cited as background for why average intensity is not marginal.)
* California ISO, "What the duck curve tells us about managing a green grid" (fact sheet, c. 2016): background on net load and evening ramps. (*verify* title/year; not directly implemented.)
* Okabe, M. & Ito, K. (2008). Color Universal Design (CUD): how to make figures and presentations that are friendly to colorblind people. (*verify* current URL.)
* Hyndman, R. J. & Athanasopoulos, G., *Forecasting: Principles and Practice* (OTexts): time-series evaluation practice.

Web sources used by the in-app learning cards (checked 2026-11-03):
EIA Today in Energy [id=1710](https://www.eia.gov/todayinenergy/detail.php?id=1710) and [id=13191](https://www.eia.gov/todayinenergy/detail.php?id=13191) (peaking plants);
[EIA FAQ id=105](https://www.eia.gov/tools/faqs/faq.php?id=105&t=3) (about 5% T&D losses, 2018-2022 average);
[PJM Capacity Market](https://www.pjm.com/markets-and-operations/rpm.aspx) and [Demand Response](https://www.pjm.com/markets-and-operations/demand-response.aspx).

## 7. Known limitations (summary)

1. The forecast-weather evaluation uses archived day-ahead temperatures from one weather model that Open-Meteo does not fully document, and covers only 2024-02 onward; the 2024 change in that archive is inferred, not confirmed. Observed-weather results are an optimistic bound.
2. The uncertainty band under-covers during a period of load growth; recalibrate regularly.
3. RTO-level PJM only. Temperature is the plain mean of six PJM-area cities (Newark, Philadelphia, Washington, Pittsburgh, Columbus, Chicago), each counting 1/6, not weighted by load or population; no zonal NJ demand.
4. Prices are illustrative and carbon is average, not marginal. Money and CO2 are modelled, not metered: they come from modelled appliance schedules, an illustrative rate table and average grid emissions, not from a meter or a bill.
5. The app depends on live EIA and Open-Meteo data; if both are unreachable (and no recent cache exists) it shows an error rather than substitute data.
6. Training data begins in 2019 and spans the 2020 anomaly without adjustment.
7. EIA data is occasionally revised or erroneous; the cleaning rule is heuristic.
8. Data refreshes hourly (`REFRESH_SECONDS`). EIA's latest PJM demand hour is typically 1 to 2 hours behind the clock, but its PJM fuel mix is about a day behind, so "live" is near-real-time for demand only.
9. The household model is three appliances with assumed power ratings and typical schedules (see Household model), not measured from a real home.
