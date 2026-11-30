# Methods, validation, and limitations

This documents how homE v3 models grid demand, what data it uses, how well the models work, and
what they cannot do. Tables and quoted results come from the scripts named in each section. A figure from a one-off run is
marked as such.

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

**Fuel-mix snapshot.** `demand/history/pjm_fuel_mix.csv` (2019-01-01 to 2026-11-21, UTC, 69,168 hourly rows, one column per EIA fuel code, MW). It is EIA-930 data, the same series the app reads live.

**Training snapshot.** `demand/history/pjm_hourly.csv` (2019-01-01 to 2026-11-20, UTC, 69,144 hourly rows)
is committed so the forecasters and tests work offline. Regenerate with `python scripts/download_history.py`.
Columns: observed demand, PJM's day-ahead demand forecast, observed temperature (`temp_c`, ERA5) and the
archived day-ahead temperature forecast (`temp_fc_c`, see below). EIA values outside 40-190 GW or isolated
one-hour spikes (>15% from the average of neighbors) are blanked as data errors (138 of 69,144 hours); the raw
feed contained values near 2 billion MW. Refreshing the file on 2026-11-28 changed none of the 68,568 existing
rows (demand, PJM forecast and temperature all identical) and added 576 new hours.

**Day-ahead temperature forecast archive (audited 2026-11-28).** An hour has `temp_fc_c` only if all six cities have a
forecast. Coverage by year: 2019 0%, 2020 0%, 2021 77.5% (first full month 2021-04), 2022 100%, 2023 99.5%,
2024 94.9%, 2025 100%, 2026 100%. Gaps: 2021-03 (26%), 2023-12 (93.5%) and 2024-01 (40%). 66 of 95 months are at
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
2025-10-31, **test** 2025-11-01 to 2026-10-31, one full recent year (8,712 of its 8,760 hours, where every model, the
actual and the forecast temperature are available; every test month is fully covered by the forecast archive). Run:
`python scripts/evaluate_forecasters.py` (writes `docs/forecast_results.csv`).

Each weather-using model is scored twice. **Observed** weather hands it the temperature that actually
happened (an optimistic bound, since nobody has that in advance). **Forecast** weather hands it the archived
24-hour-ahead forecast, which is what the live app has and the fair comparison with PJM's own forecast. The
uncertainty band is calibrated under the same weather it is scored with.

| Model | Weather | MAPE % | RMSE (MW) | Peak-hours MAPE % (top 5% of hours) | 90% band coverage |
| --- | --- | --- | --- | --- | --- |
| Naive, same hour yesterday | none | 5.22 | 6,888 | 5.45 | 0.88 |
| Naive, same hour last week | none | 8.73 | 11,952 | 13.58 | 0.91 |
| Regression baseline | observed | 4.77 | 5,683 | 5.24 | 0.78 |
| Regression baseline | forecast | 4.90 | 6,192 | 6.33 | 0.78 |
| Gradient boosting | observed | 3.69 | 4,608 | 4.90 | 0.71 |
| **Gradient boosting** | **forecast** | 3.75 | 4,741 | 4.41 | 0.73 |
| PJM's own day-ahead forecast (reference) | its own | 3.50 | 4,323 | 3.30 | n/a |

How to read this honestly:

1. Both models beat both naive baselines on MAPE and RMSE, with either kind of weather.
2. **The like-for-like row is gradient boosting with forecast weather.** It scores 3.75% against PJM's 3.50%:
   PJM is a little better on this latest year (RMSE 4,323 vs 4,741 MW). On the earlier, longer test window
   (2025-01 to 2026-11) the GBM was narrowly ahead, 3.36% vs 3.48%; the difference is the latest year's faster load
   growth (see item 4). Using forecast instead of observed temperature costs the GBM about 0.06 point of MAPE
   (the regression about 0.13).
   The forecast temperature is the six-city mean from one weather model, so it is not necessarily what PJM
   used. PJM is clearly better in the peak hours (3.30% vs 4.41%), which matter most for this app.
3. The naive lag-24 baseline is slightly generous to naive: a true day-ahead forecast would not
   know the earlier part of "yesterday" at issue time.
4. **The 90% band under-covers** (0.71-0.78 for the models, against a 0.90 target). Cause: demand drifted
   upward relative to the GBM. Its mean log error (forecast weather, `yearly_bias()` in `forecast/evaluate.py`)
   was -1.38% in 2024 (the calibration year, February on), +0.88% in 2025 and +3.24% in 2026 (actual
   above predicted). That is consistent with recent load growth in PJM, but I did not verify the cause. Trees
   cannot extrapolate a trend. The app's production model (`forecast/service.py`) trains on all but the most
   recent year and calibrates the band on that most recent year (with forecast weather), so its band
   reflects current error levels; that setup is not itself scored here.
5. The training period includes 2020 (pandemic demand shift) without special handling.
6. No hyper-parameter search was done; defaults were chosen once and not tuned on the test set.

### Demand, fuel mix and carbon

The carbon signal should respond to demand, so it is modelled, then scored on held-out months
(`forecast/fuel_mix.py`, `forecast/evaluate_fuel_mix.py`; run `python scripts/evaluate_fuel_mix.py`, which writes
`docs/fuel_mix_results.csv`).

**Data.** PJM's hourly generation by fuel from EIA-930 (`fuel-type-data`, respondent PJM), 2019-01-01 to 2026-11-21,
69,168 hours, in `demand/history/pjm_fuel_mix.csv` (`python scripts/download_fuel_mix.py`). Every fuel has values
in 99.8% of hours. PJM reports eight codes: coal, natural gas, nuclear, petroleum, other, solar, hydro and wind.

**Finding 1: demand and carbon intensity move together.** Comparing each hour with its own typical value (same hour,
same month, same year), intensity is higher when demand is higher: correlation 0.75, and about +0.053 lb/kWh for
every +10% demand (+0.065 in winter, +0.047 to +0.050 in spring, summer and fall). The 5% busiest hours average
0.928 lb/kWh against 0.789 overall. This was an exploratory check on 2019-2026 data, not a held-out test.

**Finding 2: the extra supply comes from gas and coal.** The model has one learned number per fuel, the slope of its
24-hour change in generation on the 24-hour change in demand, fitted on 2019-2023. For each extra 1,000 MW of demand
PJM supplied about 539 MW more gas, 277 MW more coal, 44 hydro, 25 other, 13 petroleum, and about zero nuclear,
solar and wind (total 897 MW; the remainder is not attributable to a PJM fuel, for example net imports). It is an
empirical merit order, not a dispatch simulation.

**The model.** Predicted fuel(t) = fuel(t - 24 h) + slope x (demand(t) - demand(t - 24 h)); intensity then comes from
the predicted mix using the cited factors above. Yesterday's observed mix is the starting point because it carries
the wind, solar, outage and fuel-price state of the grid, which demand does not reveal. The model applies to hours
whose t - 24 h has been observed, i.e. today's curve. It was tried against a gradient-boosted model per fuel using
demand and calendar alone. In a one-off run (the code is no longer in the repo, so this figure is not regenerated) it
was worse than yesterday's curve, MAE 0.071 against 0.038 lb/kWh, mostly from drift in the generation mix, so the
simpler form was adopted.

**Test.** Fit 2019-2023, test 2025-01-01 to 2026-11-21 (16,532 hours where every curve has a value; 2024 is not scored).

| Curve | MAE (lb/kWh) | MAE as % of mean | MAE when demand is >5% off yesterday | Within-day shape correlation |
| --- | --- | --- | --- | --- |
| Yesterday's curve (what the app showed before) | 0.0383 | 5.0 | 0.0479 | 0.68 |
| Demand response, our forecast demand | 0.0347 | 4.5 | 0.0360 | 0.72 |
| Demand response, observed demand (best case) | 0.0311 | 4.1 | 0.0324 | 0.76 |
| Recent typical hour (days -35 to -7) | 0.0721 | 9.4 | 0.0721 | 0.75 |

With our own demand forecast the error is about 9% lower than yesterday's curve overall and about 25% lower on hours
where demand is more than 5% different from yesterday, which is where persistence cannot know what is coming. The mean
test-period intensity is 0.765 lb/kWh, and the average within-day high-to-low swing is 0.127 lb/kWh (17%).

**What this does and does not show.** Choosing the lowest-intensity window of a given length in a local day from
each curve and then looking at the intensity that window actually had (4-hour window, lb/kWh): the demand-response
curve with forecast demand 0.728, yesterday 0.728, best possible 0.714, a fixed 6 pm start 0.788. So all the curves
find nearly the same windows, and picking a clean window instead of a fixed evening start lowers a 4-hour load's
average intensity by about 8% (the best possible is 9%). The demand response does not improve window choice over
yesterday's curve; it improves the level and shape of the predicted curve, and, unlike yesterday's curve, it reacts
to a forecast busy or quiet day. Limits: average, not marginal, emissions; stack emissions only; the slopes are
averages over all hours and seasons; the demand forecast's error passes straight through.

### Fuel-cost price model

Price should respond to demand, and to what each fuel costs, so it is estimated from both (`forecast/price_model.py`). It is not scored against PJM's published prices: no price export is committed.

**Idea.** In a merit-order market the price follows the cost of the generators at the margin, and which fuels are at
the margin depends on how high demand is. The model measures that instead of assuming a supply curve:
1. *Who supplies the next MW, by demand level.* Demand is split into seven bands (quantiles of 2019-2023). Within each
   band, each fuel's slope of 24-hour generation change on 24-hour demand change (the same measurement as above) gives
   its share of the next MW. From the lowest band to the highest: gas 66% to 56%, coal between 27% and 34%, petroleum 0.3% to 6%. Petroleum peakers appear only when demand is high.
2. *What each fuel costs per MWh.* Delivered fuel cost at power plants in the PJM states ($/MMBtu, EIA Electric
   Power Operations, `demand/fuel_costs.py`, `demand/history/pjm_fuel_costs.csv`, 2019-01 to 2026-09) times EIA's
   average heat rate (MMBtu/MWh, Table 8.1 above). The 14 PJM-footprint states are combined, weighted by the fuel
   each burned; EIA's `0` for withheld values is treated as missing, not as a free fuel; the data lags about two months,
   and a month newer than the last one published uses the last one.

Price ($/MWh) = sum over gas, coal and petroleum of (share of the next MW) x (fuel cost per MWh). Hydro, wind, solar,
nuclear and "other" take a share at zero fuel cost, which pulls the price down.

**What it says (test period 2025-01 to 2026-11, observed demand).** Mean $29/MWh;
10th/50th/90th/99th percentiles $22/$25/$40/$69; it rises with demand ($23 in the lowest-demand fifth of hours to $40
in the top 3% of hours) and is highest in winter when gas is dearest (January $56, May $23). The within-day high-to-low range
averages $4/MWh, about 14% of the mean.

**What it leaves out.** Variable operating and maintenance cost, start-up and no-load cost, congestion and losses,
scarcity pricing and capacity or ancillary charges. It is an estimate of the *energy cost*, not a market price. Gas is
the monthly delivered average for the PJM states, not a regional hub price, so winter gas spikes in constrained
parts of PJM are understated. Because it leaves these out and the within-day range is small, it should understate real
prices at the peak. Whether it does is what the validation below measures.

**Validation (not done).** The price model has not been scored against PJM's published hourly prices: no price export is
committed (PJM limits redistribution) and the scoring code was removed. It is checked only against PJM's market monitor
as a sanity range (see docs/ASSUMPTIONS.md #1-3). Treat the dollar figures accordingly.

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

* **Price curve** (`demand/pricing.py`, `forecast/price_model.py`): forecast demand is placed between demand-band centres
  (interpolated, so the price varies smoothly with demand); each band has measured shares of the next MW from gas, coal
  and petroleum, times each fuel's delivered cost per MWh (EIA fuel cost x heat rate). That gives the hourly shape and
  how big the day's swing is against a typical day (the median over history). The size and level of the swing are set
  by a published retail tariff: BGE (Maryland) Standard Offer Service Schedule RL, off-peak 12.750 and on-peak
  22.388 cents/kWh, a 9.64 cent gap. A typical day spans that gap; calmer or busier days scale it between 0.25x and 2x.
  This is needed because the fuel-cost model alone omits capacity, transmission and scarcity costs, which are most of
  a real peak/off-peak gap. PJM's market monitor reports load-weighted on-/off-peak ratios of about 1.3 (winter) to
  about 2 (summer). Wholesale (LMP) prices were not used.
* **One hourly context** (`core/hourly_context.py`): the Plan page, the Money view and the electron page all
  read the same day of demand, prices and carbon intensity, so a schedule costs the same on each. The Money
  view differs from the Plan page only in presentation (it shows the Cheapest option alone). Where data is
  missing the context names the stand-in it used (the fixed illustrative table instead of demand-driven rates; for carbon, the
  last 24 hours' observed mix instead of the modelled curve), and
  the pages show that line.
* **Carbon timing**: EIA fuel-mix periods are UTC. They are converted to the region's local hour
  (America/New_York) before the 24-hour curve is built; an earlier version used the UTC hour as the local hour,
  which shifted every carbon curve by four to five hours (`core/grid_data.py`, `tests/test_grid_data.py`).
* **Grid stress** (`demand/stress.py`): current demand against the 75th / 90th percentile of
  historical demand in the same months (this calendar month +-1): normal / elevated / strained. It is a simple, documented
  rule, not an operator's emergency status (PJM's own alerts are not used).
* **Carbon**: the generation-weighted average CO2 intensity of PJM's own hourly fuel mix (EIA `fuel-type-data`,
  respondent PJM). Today's curve is observed for hours already past and modelled for the rest from yesterday's
  mix and today's forecast demand (see "Demand, fuel mix and carbon" above), **not marginal emissions**; I know of no free marginal-emissions feed
  that I verified. Per-fuel factors are EIA's published CO2 coefficients times EIA's 2025 average heat rates:
  coal 211.63 lb/MMBtu x 10,647 Btu/kWh = 2,253 lb/MWh; natural gas 116.65 x 7,781 = 908; petroleum (distillate)
  163.45 x 10,969 = 1,793; nuclear, hydro, wind, solar and solar/wind with batteries 0. These are stack emissions
  only, not lifecycle. Sources: [EIA CO2 coefficients](https://www.eia.gov/environment/emissions/co2_vol_mass.php)
  (EPA inventory, 2022 data), [EIA Electric Power Annual Table 8.1](https://www.eia.gov/electricity/annual/html/epa_08_01.html).
  "Other", geothermal, unknown and storage codes have no factor in those sources (storage re-sells energy that was
  already counted), so they are left out of the average, not guessed at; the app reports their share (about 3.5% in
  PJM on 2026-11-28). If the fuel
  mix cannot be fetched, the app shows an error rather than an invented curve.

### Household model

The modelled home has three appliances. Each is described by what it needs, not by an hourly curve:
`rated_kw` (the power it draws while running, constant) and its daily routines (how many hours, and a typical
start time). The hourly load is rated power in the hours a routine runs. The user chooses only *when* a routine
starts; its length and the appliance's power are fixed, so energy is rated power x hours and moving a routine
never creates or removes kWh. (`core/load_model.py`, `core/home_changes.py`; `tests/test_optimize.py` pins the
daily energy below.)

| Asset | Power while running | Runs per day | Daily energy | Typical timing (naive) |
| --- | --- | --- | --- | --- |
| EV charging, Level 1 | 1.4 kW | 6 h evening | 8.4 kWh (about 30 miles; 3,066 kWh a year, matching the average U.S. car: 11,026 mi/yr per FHWA Highway Statistics 2024 Table VM-1, at 3.60 mi/kWh per DOE AFDC) | 6 PM to 12 AM |
| Water heater, electric tank | 2.4 kW average while heating | 1 h morning + 2 h evening | 7.2 kWh (2,628 kWh a year) | 6 AM; 6 PM to 8 PM |
| Lighting, LED | 0.3 kW | 2 h morning + 4 h evening | 1.8 kWh | 6 AM to 8 AM; 6 PM to 10 PM |

What each number rests on (sources read on 2026-11-28):

* **EV, 1.4 kW for 6 h = 8.4 kWh.** DOE's Alternative Fuels Data Center lists Level 1 as 120 V, about 5 miles of
  range per hour at an assumed 1.9 kW (<https://afdc.energy.gov/fuels/electricity-stations>); a DOE cost report puts
  Level 1 at 12-16 A continuous, which is 1.4-1.9 kW (the multiplication is ours). We use the low end. The daily
  energy is sized to an average U.S. car: 11,026 miles a year (FHWA Highway Statistics 2024, Table VM-1, via
  <https://afdc.energy.gov/data/10309>) at 3.60 miles per kWh (DOE AFDC,
  <https://afdc.energy.gov/vehicles/electric-emissions-sources>) is 3,063 kWh a year; 8.4 kWh a day is 3,066. The AFDC
  figures do not state charging losses, so none are added.
* **Water heater, 2.4 kW and 7.2 kWh.** DOE's life-cycle cost analysis of residential water heaters (Lekov et al.,
  LBNL, ASHRAE 2011, Table 3, built on EIA's 2005 residential survey) puts a baseline electric storage water heater
  (energy factor 0.90) at 8.9 MMBtu, or 2,604 kWh a year, about 7.1 kWh a day
  (<https://www.osti.gov/servlets/purl/1016713>). That is 46% below the DOE test procedure's figure, because real
  homes use about 41.3 gallons a day against the test's 64.2 and run lower thermostat settings. ENERGY STAR's analysis
  of a 50-gallon electric tank, 4,622 kWh a year (12.7 kWh a day), is test-procedure based and is an upper bound.
  We use 3 whole hours a day at 2.4 kW average while heating (a 4.5 kW element cycling about half the time):
  7.2 kWh, 2,628 kWh a year, within 1% of the DOE figure. The 2.4 kW is derived to hit that energy, not measured.
* **Lighting, 0.3 kW and 1.8 kWh.** EIA's 2020 survey puts lighting at about 6% of home electricity, 81 billion kWh
  (<https://www.eia.gov/tools/faqs/faq.php?id=99&t=3>). Divided by about 123 million households (a count we did
  not verify) that is roughly 650 kWh a year, or 1.8 kWh a day. EIA's 2015 figure was 1,105 kWh. The EIA page gives
  no per-household or hours-of-use figure, so 0.3 kW for 6 hours is chosen to reproduce 1.8 kWh. *Derived.*

Caveats. The typical start times are illustrations, not measured behaviour. Lighting is the least shiftable of the
three, since when you need light follows darkness and when people are home. The whole-house load has no other
appliances. The fixed fallback rate table averages $0.20/kWh and peaks at $0.38, and the naive water-heater routine
falls largely in peak hours, so its naive bill ($4.05 a day) is about 1.5 times what the same energy costs at the
table's flat average ($2.71). Read dollar figures as relative effects, not absolute bills.

## 5. Conservation UI choices

* "Follow the electron" is HTML/CSS only (no scripts): dot count and speed scale with demand;
  the peaker chip lights up when the grid is elevated or strained. It stacks vertically below 640 px and
  freezes into a static diagram under `prefers-reduced-motion`.
* Palette: Okabe-Ito color-blind-safe colors; state is always also given in text (level names, line
  styles, labels), never color alone. I did not run an automated accessibility audit or test with
  assistive technology.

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
4. Price takes its hourly shape and day-to-day swing from a fuel-cost model, scaled to one published BGE tariff (not your utility's tariff or an LMP forecast) and carbon is average, not marginal. Money and CO2 are modelled, not metered: they come from modelled appliance schedules, a fuel-cost price model scaled to a published tariff gap, and average grid emissions, not from a meter or a bill.
5. The app depends on live EIA and Open-Meteo data; if both are unreachable (and no recent cache exists) it shows an error rather than substitute data.
6. Training data begins in 2019 and spans the 2020 anomaly without adjustment.
7. EIA data is occasionally revised or erroneous; the cleaning rule is heuristic.
8. Data refreshes hourly (`REFRESH_SECONDS`). EIA's latest PJM demand hour is typically 1 to 2 hours behind the clock, but its PJM fuel mix is about a day behind, so "live" is near-real-time for demand only.
9. The household model is three appliances with assumed power ratings and typical schedules (see Household model), not measured from a real home.
10. **No personalization, and no feedback from users to the grid.** Every user gets the same schedule for the same grid state, and the forecast and price are computed as if the app's users did not exist. If many users follow the same recommendation they would pile into the same hours and move the peak instead of flattening it, the way a route recommender can move traffic. In a one-off model test where every home takes the Cheapest schedule, each million homes shifts about 4.1 GW; on Sept 1, 2026 the per-home saving fell from $1.66 a day to $0.42 at 5 million homes and below zero at 10 million, and on Jul 3, 2026 it was below zero by 5 million homes, with the day's peak moving to 1 PM and rising from 144.5 to 162.7 GW at 10 million. This is a worst case (everyone picks the same schedule; carbon not re-modelled). A real deployment would need a global optimisation across users (staggered windows or a shared per-hour capacity limit); the app does not do this.
