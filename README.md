# Flipping the Switch (homE)

A Streamlit app that shows how *when* a household uses electricity changes its cost and its carbon emissions. Pick a home asset (EV charger, water heater, lighting), shift its schedule by hand or let the app optimize it, and see the dollar and CO2 impact next to the current U.S. grid mix.

The app has three pages:

- **Plan your home** (default): walks through the house in order, from the driveway (EV charging) to the living spaces (lighting) to the utility room (water heater). Each stop has an **Optimize** option (Cheapest / Balanced / Cleanest), sliders, a naive-vs-yours load chart and cost and CO2 impact with everyday analogies. A final whole-house summary adds the combined impact, an AI-written explanation and an energy-units cheat sheet.
- **Follow the electron**: follows power from the plant down to the home, stage by stage. The power-plant stage uses the national (lower-48) fuel mix; the stages after it use PJM region demand, with a demand-vs-forecast "grid stress" chart (12 hours back, 12 ahead), an uncertainty band and short skippable learning cards.
- **The money view**: the savings-only framing most energy tools use, with **What's missing?** toggles that reveal what a money-only view leaves out (unchanged kWh, CO2, grid carbon intensity, the assumed rate plan).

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
ANTHROPIC_API_KEY=your_anthropic_key     # optional; enables the AI explanation
```

For an Anthropic gateway, set `ANTHROPIC_BASE_URL` and `ANTHROPIC_AUTH_TOKEN` instead of `ANTHROPIC_API_KEY`. Without Anthropic credentials the app still runs; the explanation shows a warning.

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
  conserve_viz.py        Stage copy and the standalone electron HTML diagram (not currently shown on a page)
  theme.py               Design tokens (palette, fonts, spacing, type) and the CSS they generate
  components.py          Custom HTML components styled with Tailwind (section header, block label, source badge, status pill, fuel legend) plus the section/block/stage layout helpers
  fuel_mix.py            Groups the fuel mix (small sources folded together) and draws the stacked bar
  styles/                tailwind.css (compiled, committed) and its tailwind.input.css source
  learning_cards.py      Skippable learning cards
  narrate.py             Claude-written explanation of the result
  analogies.py, units.py, content.py   Everyday comparisons, units cheat sheet, explanatory copy
core/                  Model and business logic (no Streamlit layout)
  load_model.py          Household "digital twin": three appliances, each with a rated power and daily routines
  home_changes.py        Reschedulable assets and routines; moves energy to a chosen window
  impact.py              Daily cost (time-of-use rate) and CO2 (grid carbon intensity by hour)
  optimize.py            Tries every start hour per routine; picks best by cost, CO2, or both
  contrast.py            Numbers behind the money view's commentary
  grid_state.py          One snapshot of the grid: observed demand, forecast + band, stress level, price curve
  hourly_context.py      The day's demand, price and carbon by local hour, shared by every page
  grid_data.py           Hourly fuel mix from the EIA API (falls back to grid_mix_cache.json)
  progress.py            Logged "progress" entries (progress.json, gitignored)
demand/                Demand data layer
  providers.py           EIA + Open-Meteo live provider (and the archived-forecast fetcher), with a disk cache used only as a fallback
  history.py, history/   Committed PJM hourly snapshot used to train the forecasters
  features.py, pricing.py, stress.py, types.py
forecast/              DemandForecaster interface; naive, regression and gradient-boosting models; time-split evaluation
scripts/               download_history.py, evaluate_forecasters.py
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
python scripts/audit_forecast_weather.py  # coverage and error of the archived day-ahead temperature forecasts
python scripts/evaluate_forecasters.py   # time-split MAPE/RMSE of each forecaster vs. naive baselines
python scripts/download_fuel_mix.py      # refresh demand/history/pjm_fuel_mix.csv (PJM generation by fuel)
python scripts/evaluate_fuel_mix.py      # does demand predict carbon intensity? scored on held-out months
python scripts/download_fuel_costs.py    # monthly delivered gas, coal and petroleum cost for the PJM states (EIA)
python scripts/evaluate_price_model.py   # the fuel-cost price model; scores it against PJM prices if you add an export
```

## Data sources

| Data | Source | Key? | Notes |
| --- | --- | --- | --- |
| Hourly PJM demand (and PJM's day-ahead forecast) | [EIA Open Data](https://www.eia.gov/opendata/) `electricity/rto/region-data` | `EIA_API_KEY` (free) | Hourly, UTC. JSON responses are capped at 5,000 rows per request. |
| Fuel mix | EIA `fuel-type-data` (PJM, plus the U.S. total for the power-plant chart) | `EIA_API_KEY` | PJM's last three days, used as the carbon signal; the committed history fits the demand response. |
| Temperature (recent, forecast, history) | [Open-Meteo](https://open-meteo.com/) | none | Free tier is **non-commercial** and requires CC-BY 4.0 attribution; 10,000 calls/day per IP. |

The default region is PJM (which includes New Jersey). Details, checks and caveats are in [docs/METHODS.md](docs/METHODS.md).

## How it works

**Demand and price:** the hourly price used by the planner isn't a fixed table. The forecast says which hours of today will be busiest, and the app's illustrative prices are assigned to hours in that order (same price levels, different timing). If forecasting fails, the fixed table is used.

**Forecasting:** the forecasters are trained on the committed PJM history (`demand/history/pjm_hourly.csv`). At run time they use recent observed demand plus Open-Meteo's temperature forecast for each hour being predicted, so forecast weather does feed the live predictions. Temperature is the simple average of six PJM-area cities (Newark, Philadelphia, Washington, Pittsburgh, Columbus, Chicago), each weighted equally and not by how much electricity it represents. They predict up to 168 hours ahead with a 90% uncertainty band.

**Optimizer:** for each routine, it keeps the run length the same and tries all 24 start hours, scoring each on the app's own rate table and hourly carbon curve. Cheapest minimizes cost, Cleanest minimizes CO2, and Balanced weighs both relative to the naive schedule.

## Limitations

- Electricity rates are **illustrative**, not tied to a real utility. Their *timing* follows forecast demand, but the dollar levels do not. Per-fuel CO2 factors are EIA's published coefficients times EIA's average heat rates (see METHODS). So the dollar and CO2 figures are **modeled, not metered**: they come from modeled appliance schedules, an illustrative rate table and average grid emissions, not from a smart meter or a real bill. Read them as the relative effect of moving a load.
- The carbon signal is the **average** CO2 intensity of PJM's own fuel mix, not marginal emissions. Hours of today that have already happened use the observed mix; the rest use yesterday's observed mix moved by a measured demand response to today's forecast demand (gas and coal take most extra demand; see METHODS for the test). It counts direct stack emissions only, and leaves out the few percent of generation ("other", storage) with no published factor. If that data is unavailable, it falls back to the last 24 hours' mix, then to a labelled illustrative curve.
- Demand forecasts are tested on archived day-ahead weather forecasts (and, as an optimistic bound, on observed weather). With forecast weather the gradient-boosting model's error is <!--v:gbm_forecast_mape-->3.36<!--/v-->% against PJM's own <!--v:pjm_mape-->3.48<!--/v-->%, but PJM is better at peak hours. The forecast's 90% band under-covers (about <!--v:coverage_pct_range-->69-81%<!--/v-->) on the 2025-26 test period because PJM load has been growing. See [docs/METHODS.md](docs/METHODS.md) for results and limits.
- "Progress" entries are modelled plans that you log yourself, not metered savings.
- Rescheduling **moves** energy use; it doesn't reduce total kWh. Savings are in cost and CO2.
- The money view's monthly and yearly figures just multiply one day by 30 or 365.
- The money view uses the static price table (it illustrates the status quo).
- The modeled home has three appliances (lighting, EV charging and the water heater). Each has an assumed power while running and a typical daily schedule (listed with sources in [docs/METHODS.md](docs/METHODS.md)), not measured from a real home. You choose only *when* each routine starts; its length and power are fixed, so shifting never changes the energy used. It is not a full home.

## Troubleshooting

- *"Grid data isn't available"* or the conserve page error: check `EIA_API_KEY` and your network connection. The app needs live EIA data and does not generate substitute data.
- *"Cached data" badge*: live demand couldn't be fetched, so the most recent saved copy (under 24 hours old) is shown. The reason is displayed next to the badge.
- If `streamlit` or `pytest` fail with "bad interpreter" after moving the project folder, recreate the virtualenv (`python3 -m venv .venv`) or use the `python -m ...` forms.
