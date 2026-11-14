# Methods, validation, and limitations

This documents how homE v3 models grid demand, what data it uses, how well the models work, and
what they cannot do. Numbers below were produced by the scripts named in each section on
2026-11-03/04 and can be regenerated.

## 1. Data sources

All checked against current documentation or live responses on 2026-11-03.

| Source | Used for | Auth / limits / terms (as found) |
| --- | --- | --- |
| EIA Open Data v2, route `electricity/rto/region-data` | Hourly PJM demand (`D`) and PJM's own day-ahead demand forecast (`DF`), 2019 onward, UTC periods | Free API key (`EIA_API_KEY`). JSON responses capped at 5,000 rows (paginate with `offset`/`length`). Docs give no numeric rate limit, only that excessive use suspends a key temporarily. Subject to EIA's reuse policy. |
| Open-Meteo forecast and archive APIs | Hourly 2 m temperature (recent + 16-day forecast; ERA5-based history) | No key. Free tier is **non-commercial only**, CC-BY 4.0 (**attribution required**), 600 calls/min, 5,000/h, <10,000/day per IP. The archive lags about 5 days. |
| EIA `fuel-type-data` | Hourly generation mix (existing code) | Same EIA key. |
| PJM Data Miner 2 | Not used | I could not read its documentation (page returned no content), so I did not depend on it. EIA already republishes PJM balancing-authority demand. **Verify** before adding direct PJM feeds (registration/keys unknown). |

Attribution: weather data by [Open-Meteo.com](https://open-meteo.com/) (CC-BY 4.0); demand and fuel mix from the U.S. Energy Information Administration.

**Region.** PJM Interconnection, which includes New Jersey. Weather is the equal-weighted mean of six
PJM-area points (Newark, Philadelphia, Washington DC, Pittsburgh, Columbus, Chicago). This is an
assumption chosen because RTO-wide load responds to RTO-wide weather; it is not population- or
load-weighted. Zonal (NJ-only) demand is not modelled.

**Training snapshot.** `demand/history/pjm_hourly.csv` (2019-01-01 to 2026-10-27, UTC) is committed so
the app, simulator and tests work offline. Regenerate with `python scripts/download_history.py`.
EIA values outside 40-190 GW or isolated one-hour spikes (>15% from the average of neighbors) are
blanked as data errors (138 of 68,568 hours); the raw feed contained values near 2 billion MW.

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

Time-based split, never random: **train** 2019-2023, **calibrate** 2024, **test** 2025-01-01 to
2026-10-27 (15,912 hours where every model and the actual are available). Run:
`python scripts/evaluate_forecasters.py` (writes `docs/forecast_results.csv`).

| Model | MAPE % | RMSE (MW) | Peak-hours MAPE % (top 5% of hours) | 90% band coverage |
| --- | --- | --- | --- | --- |
| Naive, same hour yesterday | 5.07 | 6,627 | 5.17 | 0.90 |
| Naive, same hour last week | 8.73 | 11,950 | 12.64 | 0.91 |
| Regression baseline | 4.19 | 5,140 | 4.78 | 0.79 |
| Gradient boosting | **3.17** | **4,069** | 4.20 | 0.75 |
| PJM's own day-ahead forecast (reference) | 3.50 | 4,280 | **3.22** | n/a |

How to read this honestly:

1. Both models beat both naive baselines on MAPE and RMSE.
2. **The comparison with PJM's day-ahead forecast is not like-for-like.** Our models are given
   *observed* (reanalysis) temperature; PJM forecast with *forecast* weather one day ahead. In live use our
   model also receives forecast weather, and its error will be higher. PJM is also better in the
   peak hours, which matter most for this app. Do not read "GBM beats PJM" as a real-world claim.
3. The naive lag-24 baseline is slightly generous to naive: a true day-ahead forecast would not
   know the earlier part of "yesterday" at issue time.
4. **The 90% band under-covers** (0.75-0.79) on the test period. Cause, from the error analysis:
   demand drifted upward relative to the models: the GBM's mean log error was about -0.3% in the
   calibration year, +1.2% in 2025 and +3.1% in 2026 (actual above predicted). That is consistent with
   recent load growth in PJM, but I did not verify the cause. Trees cannot extrapolate a trend. An
   experiment predicting demand *relative to* recent same-hour demand reduced the drift effect (coverage 0.82)
   but worsened MAPE (3.39%), so it was not adopted. The app's production model (`forecast/service.py`)
   instead trains on all but the most recent year and calibrates the band on that most recent year,
   so its band reflects current error levels.
5. The training period includes 2020 (pandemic demand shift) without special handling.
6. No hyper-parameter search was done; defaults were chosen once and not tuned on the test set.

## 3. Real-time layer and simulator

`demand/providers.py`: `LiveProvider` (EIA + Open-Meteo) -> disk cache (10-minute freshness; stale copies
up to 24 h are used if live fails) -> `SimulatedProvider`. The UI shows a visible badge for
live / cached / SIMULATED. Network failures, a missing key, and parse errors all degrade rather than
crash (tested with the network mocked, `tests/test_providers.py`).

### Simulator (`demand/simulator.py`)

* Temperature = harmonic climatology (annual x diurnal) + seasonally scaled AR(1) anomaly + occasional
  heat waves (June-August) and cold snaps (December-February).
* Log demand = the fitted calendar x temperature regression above + AR(1) residual + occasional
  evening-ramp events (+3-7% load, 17:00-21:00 local, ~4% of days).
* Fitted from history: regression coefficients, AR(1) coefficients and variances, temperature
  climatology and seasonal anomaly spread. **Assumed, not fitted:** event frequencies and sizes
  (`EVENT_PARAMS`).

### Validation vs. history (`scripts/validate_simulator.py`, `tests/test_simulator_stats.py`)

Four simulated years (seed 7) compared with the matching historical window:

| Statistic | Historical | Simulated |
| --- | --- | --- |
| Mean demand (MW) | 90,595 | 90,808 (0.24% off) |
| Mean daily peak/valley ratio | 1.330 | 1.328 |
| Autocorrelation, lag 1 h / 24 h / 168 h | 0.982 / 0.911 / 0.770 | 0.976 / 0.870 / 0.723 |
| Seasonal daily-profile RMSE (relative to the seasonal mean) | | summer 2.2%, winter 1.5%, shoulder 0.8% |
| Quantiles 1% / 10% / 50% / 90% / 99% / 99.9% (MW) | 64.5k / 72.0k / 88.0k / 111.9k / 136.4k / 145.8k | 64.6k / 73.0k / 88.0k / 112.3k / 139.3k / 160.2k |

Weaknesses: (a) **in-sample** (the simulator is fitted on the same history, so this checks
internal consistency, not out-of-sample skill); (b) the single AR(1) term under-represents
24 h and weekly memory; (c) the extreme upper tail is about 10% too high at the 99.9th percentile
(the 99th is within 2%). The tests assert these tolerances so regressions are caught.

## 4. From demand to the app's price and stress signals

* **Price curve** (`demand/pricing.py`): hours are ranked by forecast demand and assigned the
  previously static illustrative TOU table's prices in the same rank order. Levels (min, max, mean) are
  unchanged, but the expensive hours move with forecast demand. This is a stylized retail analogue of the
  link between load and price, not a tariff or wholesale-price forecast. Wholesale (LMP) prices
  were not used.
* **Grid stress** (`demand/stress.py`): current demand against the 75th / 90th percentile of
  historical demand in the same season (month +-1): normal / elevated / strained. It is a simple, documented
  rule, not an operator's emergency status (PJM's own alerts are not used).
* **Avoided peak** (`ShiftEffect`): household kW reduction averaged over the day's four highest
  forecast-demand hours. The "if 100,000 homes" line is plain multiplication and labelled as a what-if.
* **Carbon**: the average fuel-mix intensity (this app's illustrative per-fuel factors), **not
  marginal emissions**; I know of no free marginal-emissions feed that I verified. If the fuel
  mix cannot be fetched, an illustrative curve that rises with demand (0.75-1.05 lb/kWh) is used and labelled.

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
* California ISO, "What the duck curve tells us about managing a green grid" (fact sheet, c. 2016): background on net load and evening ramps. (*verify* title/year; not directly implemented. The simulator's evening-ramp events are a loose analogue only.)
* Okabe, M. & Ito, K. (2008). Color Universal Design (CUD): how to make figures and presentations that are friendly to colorblind people. (*verify* current URL.)
* Hyndman, R. J. & Athanasopoulos, G., *Forecasting: Principles and Practice* (OTexts): time-series evaluation practice.

Web sources used by the in-app learning cards (checked 2026-11-03):
EIA Today in Energy [id=1710](https://www.eia.gov/todayinenergy/detail.php?id=1710) and [id=13191](https://www.eia.gov/todayinenergy/detail.php?id=13191) (peaking plants);
[EIA FAQ id=105](https://www.eia.gov/tools/faqs/faq.php?id=105&t=3) (about 5% T&D losses, 2018-2022 average);
[PJM Capacity Market](https://www.pjm.com/markets-and-operations/rpm.aspx) and [Demand Response](https://www.pjm.com/markets-and-operations/demand-response.aspx).

## 7. Known limitations (summary)

1. Test-set weather is observed, not forecast; real-world accuracy will be worse than reported.
2. The uncertainty band under-covers during a period of load growth; recalibrate regularly.
3. RTO-level PJM only; weather points are equal-weighted, not load-weighted; no zonal NJ demand.
4. Prices are illustrative and carbon is average, not marginal; money and CO2 are modelled, not metered.
5. The simulator is validated in-sample; its extreme tail is about 10% high; event parameters are assumptions.
6. Training data begins in 2019 and spans the 2020 anomaly without adjustment.
7. EIA data is occasionally revised or erroneous; the cleaning rule is heuristic.
8. `st.cache_data` (10 min) is "real-time" only at that granularity; EIA publishes hourly with a delay.
9. The household model is four appliances and a synthetic schedule (unchanged from v2).
