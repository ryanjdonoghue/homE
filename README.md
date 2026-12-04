# Flipping the Switch (homE)

A Streamlit app that shows how *when* a household uses electricity changes its cost and its carbon emissions. Pick a home asset (EV charger, water heater, lighting), shift its schedule by hand or let the app optimize it, and see the dollar and CO2 impact next to the current U.S. grid mix.

The app has three pages, in story order: see the grid, plan a day, then see what a money-only view hides.

- **Follow the electron** (default, the start of the story): follows power from the plant down to the home, stage by stage. The power-plant stage uses the national (lower-48) fuel mix; the stages after it use PJM region demand, with a demand-vs-forecast "grid stress" chart (12 hours back, 12 ahead), an uncertainty band and short skippable learning cards.
- **Plan your home**: walks through the house in order, from the driveway (EV charging) to the living spaces (lighting) to the utility room (water heater). Each stop has an **Optimize** option (Cheapest / Balanced / Cleanest), sliders, a naive-vs-yours load chart and cost and CO2 impact with everyday analogies. A final whole-house summary adds the combined impact, a Cheapest / Balanced / Cleanest comparison and an energy-units cheat sheet.
- **The money view**: the savings-only framing most energy tools use, with **What's missing?** toggles that reveal what a money-only view leaves out (unchanged kWh, CO2, grid carbon intensity, the assumed rate plan).

## Why this exists: a peak day

On a hot summer day, the cheapest schedule and the cleanest schedule are different schedules. Sept 1, 2026 (PJM peak demand 143.5 GW), all three appliances, one day:

| Schedule | Money saved per day | CO2 avoided per day | Grid demand when it runs |
|---|---|---|---|
| Cheapest | $1.67 | 0.51 lb | 106.0 GW |
| Balanced | $1.57 | 1.05 lb | 107.6 GW |
| Cleanest | $0.81 | 1.20 lb | 118.0 GW |

Following the bill-only schedule gives up 0.69 lb of CO2 a day against the cleanest one, in return for $0.85 more a day.

Over the year Nov 1, 2025 to Oct 31, 2026 (all 365 days), one 6 AM snapshot per day, nothing scaled:

| Schedule | Money saved per year | CO2 avoided per year |
|---|---|---|
| Cheapest | $412 | 103 lb |
| Balanced | $328 | 339 lb |
| Cleanest | $157 | 426 lb |

Choosing clean over cheap costs about $255 a year for about 323 lb of extra CO2 avoided. Balanced keeps about 80% of the cheapest schedule's savings and about 80% of the cleanest schedule's CO2. On 119 of the 365 days the cheapest schedule emits more CO2 than the naive one (36 of 92 summer days), and on 358 of 365 days the cleanest schedule runs when the grid is busier. The app lets the user make that choice; it never imposes it.

These are one-off model runs on the committed history, not what the app shows today. The demand forecaster was trained only on data before Nov 1, 2025, so every day is out of sample, but it was given the temperature that actually occurred rather than a day-ahead forecast (a small optimistic effect: 3.69% vs 3.75% error) (the price and carbon response models are fitted on all the committed history, including that year). Every figure is relative to the assumed naive schedule and price in [docs/ASSUMPTIONS.md](docs/ASSUMPTIONS.md). Emissions are average, not marginal, and nothing here is metered.

## Forecast accuracy

The gradient-boosting demand forecast drives both price and emissions, so its error matters. Tested on a full year it had never seen (Nov 1, 2025 to Oct 31, 2026; 8,712 hours scored), with the day-ahead temperature forecast the live app uses. Trained on 2019-2023, uncertainty band calibrated on 2024-02 to 2025-10.

| Forecast | Average error (MAPE) | Typical miss (RMSE) | Error at the busiest 5% of hours | Share of hours inside its 90% band |
|---|---|---|---|---|
| Past day (same hour yesterday) | 5.22% | 6,888 MW | 5.45% | 88% |
| Regression | 4.90% | 6,192 MW | 6.33% | 78% |
| **Gradient boosting (the app)** | **3.75%** | **4,741 MW** | **4.41%** | 73% |
| PJM's own day-ahead forecast (reference) | 3.50% | 4,323 MW | 3.30% | n/a |

- The gradient-boosting forecast has about 28% less error than the past-day baseline and about 23% less than regression.
- PJM's own forecast is still slightly better overall and clearly better at peak hours, which matter most for this app.
- The band is meant to cover 90% of hours but covers about 73%: demand has grown faster than the model learned (mean error +3.2% in 2026, actual above predicted), so treat the band as too narrow.
- Using observed instead of forecast temperature would give 3.69% (an optimistic bound, since nobody has tomorrow's weather in advance).
- Earlier, on 2025-01 to 2026-11, the same model scored 3.36% against PJM's 3.48%. The latest year is harder, which is why it moved. Results are in `docs/forecast_results.csv`; rerun with `python scripts/evaluate_forecasters.py`.

## Setup

Requires Python 3.10+.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Copy `.env.example` to `.env` and fill it in (never commit `.env`):

```
EIA_API_KEY=your_eia_key                 # required; free at https://www.eia.gov/opendata/
```


**The app expects live EIA data.** "Live" means the latest completed hour EIA has published. For PJM **demand** that is typically 1 to 2 hours behind the clock; PJM's **fuel mix** is published much later (about a day behind when checked on 2026-11-28), so the carbon curve for today is mostly modelled from yesterday's mix and forecast demand, and its label says how many hours are observed. Demand, fuel mix and weather are fetched at most once an hour. Weather comes from Open-Meteo (recent hours plus its forecast). The app never substitutes made-up demand. If live data can't be fetched it falls back to the most recent cached copy (under 24 hours old, and the badge says "Cached"); the cache is used only as a fallback, never ahead of live data. If there is no usable cache, the Follow-the-electron page shows an error and the planner uses its static price table.

## Run

```bash
streamlit run app.py
```

## Tests

```bash
python -m pytest
```

Network calls are mocked in the tests. Forecaster and grid-state tests replay a slice of the committed PJM history (`tests/history_provider.py`).

## Project structure

```
app.py                 Streamlit entrypoint: routes between the three pages
app_pages/             The pages
  planner.py             Plan your home
  conserve.py            Follow the electron
  money_view.py          The money view
ui/                    Presentation helpers and copy
  ui_common.py           Shared UI helpers and cached grid fetches
  conserve_viz.py        Follow-the-electron stage copy, stress-level labels and fuel colors
  theme.py               Design tokens (palette, fonts, spacing, type) and the CSS they generate
  components.py          Custom HTML components styled with Tailwind (section header, block label, source badge, status pill, fuel legend) plus the section/block/stage layout helpers
  fuel_mix.py            Groups the fuel mix (small sources folded together) and draws the stacked bar
  styles/                tailwind.css (compiled, committed) and its tailwind.input.css source
  learning_cards.py      Skippable learning cards
  analogies.py, units.py, content.py   Everyday comparisons, units cheat sheet, explanatory copy
core/                  Model and business logic (no Streamlit layout)
  load_model.py          Household "digital twin": three appliances, each with a rated power and daily routines
  home_changes.py        Reschedulable assets and routines; moves energy to a chosen window
  impact.py              Daily cost (hourly price) and CO2 (grid carbon intensity by hour); emission factors
  optimize.py            Tries every start hour per routine; picks best by cost, CO2, or both
  contrast.py            Numbers behind the money view's commentary
  grid_state.py          One snapshot of the grid: observed demand, forecast + band, stress level, price curve
  hourly_context.py      The day's demand, price and carbon by local hour, shared by every page
  grid_data.py           Hourly fuel mix from the EIA API (falls back to grid_mix_cache.json)
demand/                Demand data layer
  providers.py           EIA + Open-Meteo live provider (and the archived-forecast fetcher), with a disk cache used only as a fallback
  history.py, history/   Committed PJM hourly snapshot used to train the forecasters
  features.py, stress.py, types.py   Forecast features, grid-stress thresholds, shared types
  pricing.py             Turns the fuel-cost price model's output into hourly retail $/kWh (calibrated to a published tariff)
  fuel_costs.py          Monthly delivered fuel costs (EIA) for the price model
forecast/              DemandForecaster interface; naive, regression and gradient-boosting models; time-split evaluation
  fuel_mix.py            Demand -> fuel mix -> carbon intensity response
  price_model.py         Demand -> marginal fuels -> fuel-cost price
  service.py             The fitted models the app uses
scripts/               Data downloads and model evaluations (listed under Scripts)
tests/                 pytest suite
docs/METHODS.md        Data sources, forecasting methods, validation results, limitations
```

## Styling

The look is defined in one place, `ui/theme.py` (colors, fonts, a 4px spacing scale, a type scale). Three layers use it:

- **`.streamlit/config.toml`** is the native Streamlit theme for widgets. It mirrors the Plan palette, and `tests/test_theme.py` fails if the two drift apart or a text pair falls below WCAG AA contrast. Run `streamlit run app.py` from the repo root so the file is found.
- **CSS variables and rules** injected by `inject_theme()`. The Money view passes its own dark-red palette and extra accent rules.
- **Tailwind** for the few custom components in `ui/components.py`. Classes are prefixed `tw-`, Preflight is off, and every value points at a token variable. The compiled `ui/styles/tailwind.css` is committed, so running the app needs no Node. After you add or change a `tw-` class, rebuild it:

```bash
npm install          # once
npm run build:css
```

`tests/test_components.py` fails if a class used in `components.py` is missing from the compiled file.

Fonts (Barlow Condensed, IBM Plex Sans, IBM Plex Mono) load from Google Fonts in the viewer's browser.

## Scripts

```bash
python scripts/download_history.py       # refresh demand/history/pjm_hourly.csv (needs EIA_API_KEY)
python scripts/evaluate_forecasters.py   # time-split MAPE/RMSE of each forecaster vs. naive baselines
python scripts/download_fuel_mix.py      # refresh demand/history/pjm_fuel_mix.csv (PJM generation by fuel)
python scripts/evaluate_fuel_mix.py      # does demand predict carbon intensity? scored on held-out months
python scripts/download_fuel_costs.py    # monthly delivered gas, coal and petroleum cost for the PJM states (EIA)
```

## Data sources

| Data | Source | Key? | Notes |
| --- | --- | --- | --- |
| Hourly PJM demand (and PJM's day-ahead forecast) | [EIA Open Data](https://www.eia.gov/opendata/) `electricity/rto/region-data` | `EIA_API_KEY` (free) | Hourly, UTC. JSON responses are capped at 5,000 rows per request. |
| Fuel mix | EIA `fuel-type-data` (PJM, plus the U.S. total for the power-plant chart) | `EIA_API_KEY` | PJM's last three days, used as the carbon signal; the committed history fits the demand response. |
| Temperature (recent, forecast, history) | [Open-Meteo](https://open-meteo.com/) | none | Free tier is **non-commercial** and requires CC-BY 4.0 attribution; 10,000 calls/day per IP. |

The default region is PJM (which includes New Jersey). Details, checks and caveats are in [docs/METHODS.md](docs/METHODS.md).

## How it works

**Demand and price:** the hourly price is derived from the demand forecast. Forecast demand picks which fuels (gas, coal, petroleum) supply the next MW, their delivered fuel costs give an energy cost per hour, and the result is scaled to a published Maryland (BGE) time-of-use tariff gap to give a retail $/kWh. Emissions come from the same forecast through a measured demand-to-fuel-mix response. If forecasting fails, a fixed illustrative table is used and the page says so.

**Forecasting:** the forecasters are trained on the committed PJM history (`demand/history/pjm_hourly.csv`). At run time they use recent observed demand plus Open-Meteo's temperature forecast for each hour being predicted, so forecast weather does feed the live predictions. Temperature is the simple average of six PJM-area cities (Newark, Philadelphia, Washington, Pittsburgh, Columbus, Chicago), each weighted equally and not by how much electricity it represents. They predict up to 168 hours ahead with a 90% uncertainty band.

**Optimizer:** for each routine, it keeps the run length the same and tries all 24 start hours, scoring each on the day's forecast-driven price and carbon curves. Cheapest minimizes cost, Cleanest minimizes CO2, and Balanced weighs both relative to the naive schedule.

**Personalization and data:** there is none. The household is one fixed model home (three appliances with assumed routines), so every user sees the same recommendation for the same grid state. The inputs are PJM hourly demand (EIA, 1 to 2 hours behind), Open-Meteo's temperature forecast, PJM's fuel mix (about a day behind), EIA's monthly fuel costs and a published BGE tariff gap; the page names which price and carbon sources it is using and whether any are stand-ins. Real-time here means hourly, not sub-hourly: EIA publishes demand hourly, and the app refreshes hourly.

**Checks:** each schedule the optimizer returns was re-derived by brute force over every start hour and matches; total kWh never changes when a routine moves (tested); emission factors are EIA's published coefficients times EIA heat rates.

## Limitations

- Electricity rates are **modelled**, not tied to a real utility: the hours' order and day-to-day swing come from a forecast-driven fuel-cost model, scaled to one published BGE time-of-use tariff (see docs/ASSUMPTIONS.md). Per-fuel CO2 factors are EIA's published coefficients times EIA's average heat rates (see METHODS). So the dollar and CO2 figures are **modeled, not metered**: they come from modeled appliance schedules, a modelled rate and average grid emissions, not from a smart meter or a real bill. Read them as the relative effect of moving a load.
- The carbon signal is the **average** CO2 intensity of PJM's own fuel mix, not marginal emissions. Hours of today that have already happened use the observed mix; the rest use yesterday's observed mix moved by a measured demand response to today's forecast demand (gas and coal take most extra demand; see METHODS for the test). It counts direct stack emissions only, and leaves out the few percent of generation ("other", storage) with no published factor. If the forecast-adjusted curve is unavailable, it falls back to the last 24 hours' mix.
- Demand forecasts are tested on archived day-ahead weather forecasts (and, as an optimistic bound, on observed weather), over the most recent full year. With forecast weather the gradient-boosting model's error is 3.75% against PJM's own 3.50%, and PJM is better at peak hours (3.30% vs 4.41%). The forecast's 90% band covers only about 73% of hours because PJM load has been growing faster than the model learned. See [docs/METHODS.md](docs/METHODS.md) for results and limits.
- **Second-order effects (herding).** The app treats the grid as unaffected by its users (a price-taker assumption). If many users get the same recommendation, they pile into the same cheap, clean hours and move the peak instead of flattening it, as route-recommenders can do to traffic. A one-off test on the model, in which every home takes the Cheapest schedule and the price model is re-run on the changed demand: on Sept 1, 2026, each million homes shifts about 4.1 GW of load; the per-home saving falls from $1.67 a day (no one else shifts) to $1.50 at 1 million homes, $0.44 at 5 million and below zero at 10 million. On Jul 3, 2026 it is below zero by 5 million homes, and at 10 million the day's peak moves to 1 PM and rises from 145.9 to 161.2 GW. This is a worst case (everyone picks the same schedule, carbon not re-modelled), but it is why a real deployment would need a global optimisation across users, for example staggering recommended windows or a shared capacity limit per hour. The app does not do that.
- Rescheduling **moves** energy use; it doesn't reduce total kWh. Savings are in cost and CO2.
- The money view's monthly and yearly figures just multiply one day by 30 or 365.
- The money view uses the static price table (it illustrates the status quo).
- The modeled home has three appliances (lighting, EV charging and the water heater). Each has an assumed power while running and a typical daily schedule (listed with sources in [docs/METHODS.md](docs/METHODS.md)), not measured from a real home. You choose only *when* each routine starts; its length and power are fixed, so shifting never changes the energy used. It is not a full home.

## Troubleshooting

- *"Grid data isn't available"* or the conserve page error: check `EIA_API_KEY` and your network connection. The app needs live EIA data and does not generate substitute data.
- *"Cached data" badge*: live demand couldn't be fetched, so the most recent saved copy (under 24 hours old) is shown. The reason is displayed next to the badge.
- If `streamlit` or `pytest` fail with "bad interpreter" after moving the project folder, recreate the virtualenv (`python3 -m venv .venv`) or use the `python -m ...` forms.
