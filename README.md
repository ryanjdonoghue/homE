# Flipping the Switch (homE)

A Streamlit app that shows how *when* a household uses electricity changes its cost and its carbon emissions. Pick a home asset (EV charger, water heater, lighting), shift its schedule by hand or let the app optimize it, and see the dollar and CO2 impact next to the current U.S. grid mix.

The app has three pages:

- **Plan your home** (default): grid mix, schedule controls, an **Optimize for me** button (Cheapest / Balanced / Cleanest), a naive-vs-yours load chart, cost and CO2 impact with everyday analogies, an energy-units cheat sheet, and an AI-written explanation.
- **Follow the electron** (new in v3): an animated generation-to-home explainer driven by current PJM grid demand and the same U.S. fuel mix as the Plan page, a demand-vs-forecast "grid stress" chart (12 hours back, 12 ahead) with an uncertainty band, and short skippable learning cards.
- **The money view**: the savings-only framing most energy tools use, with **What's missing?** toggles that reveal what a money-only view leaves out (unchanged kWh, CO2, grid carbon intensity, the assumed rate plan).

## Setup

Requires Python 3.10+.

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

Copy `.env.example` to `.env` and fill it in (never commit `.env`):

```
EIA_API_KEY=your_eia_key                 # free at https://www.eia.gov/opendata/; enables live PJM demand
ANTHROPIC_API_KEY=your_anthropic_key     # needed for the AI explanation
```

**No key or no network?** The app still runs. Grid demand falls back to a cached copy and then to a
statistical **simulation** fitted to PJM history; the UI shows a "Live / Cached / SIMULATED" badge so you
always know which you are seeing. Only the AI explanation and the raw fuel-mix list need credentials.

For an Anthropic gateway, set `ANTHROPIC_BASE_URL` and `ANTHROPIC_AUTH_TOKEN` instead of `ANTHROPIC_API_KEY`. Without Anthropic credentials the app still runs; the explanation shows a warning.

## Data sources

| Data | Source | Key? | Notes |
| --- | --- | --- | --- |
| Hourly PJM demand (and PJM's day-ahead forecast) | [EIA Open Data](https://www.eia.gov/opendata/) `electricity/rto/region-data` | `EIA_API_KEY` (free) | Hourly, UTC. JSON responses are capped at 5,000 rows per request. |
| Temperature (recent, forecast, history) | [Open-Meteo](https://open-meteo.com/) | none | Free tier is **non-commercial** and requires CC-BY 4.0 attribution; 10,000 calls/day per IP. |
| Fuel mix | EIA `fuel-type-data` | `EIA_API_KEY` | As in v2. |

The default region is PJM (which includes New Jersey). Details, checks and caveats are in [docs/METHODS.md](docs/METHODS.md).

## Run

```bash
python3 -m streamlit run app.py
```

## Tests

```bash
python3 -m pytest
```

Network calls are mocked in the tests. The simulator tests compare simulated and historical statistics.

## Scripts

```bash
python scripts/download_history.py       # refresh demand/history/pjm_hourly.csv (needs EIA_API_KEY)
python scripts/validate_simulator.py     # simulated vs. historical profile, peak/valley, autocorrelation, quantiles
python scripts/evaluate_forecasters.py   # time-split MAPE/RMSE of each forecaster vs. naive baselines
```

## How it works

| File | Role |
| --- | --- |
| `app.py` | Router between the two pages |
| `planner.py`, `money_view.py` | The two pages |
| `ui_common.py` | Shared UI helpers and cached grid fetches |
| `conserve.py`, `conserve_viz.py`, `learning_cards.py`, `progress.py` | The conservation page: explainer visual and learning cards |
| `grid_state.py` | One snapshot of the grid: observed demand, forecast + band, stress level, demand-shaped price curve |
| `demand/` | Data layer: `providers.py` (live / cached / simulated), `simulator.py`, `features.py`, `pricing.py`, `stress.py`, and the committed `history/` snapshot |
| `forecast/` | `DemandForecaster` interface; naive, regression and gradient-boosting models; time-split evaluation |
| `grid_data.py` | Pulls hourly fuel mix from the EIA API; falls back to `grid_mix_cache.json` if the API fails |
| `load_model.py` | Household "digital twin": appliances and their hourly kW |
| `home_changes.py` | Reschedulable assets and their routines; moves energy to a chosen window |
| `impact.py` | Daily cost (time-of-use rate) and CO2 (grid carbon intensity by hour) |
| `optimize.py` | Tries every start hour for each routine and picks the best by cost, CO2, or both |
| `contrast.py` | Numbers behind the money view's commentary |
| `analogies.py`, `units.py`, `content.py` | Everyday comparisons, the units cheat sheet, and explanatory copy |
| `narrate.py` | Claude-written explanation of the result |

**Demand and price:** the hourly price used by the planner is no longer a fixed table. The forecast says which hours of today will be busiest, and the app's illustrative prices are assigned to hours in that order (same price levels, different timing). If forecasting fails, the old fixed table is used.

**Optimizer:** for each routine, it keeps the run length the same and tries all 24 start hours, scoring each on the app's own rate table and hourly carbon curve. Cheapest minimizes cost, Cleanest minimizes CO2, and Balanced weighs both relative to the naive schedule.

## Limitations

- Electricity rates and per-fuel emissions factors are **illustrative**, not tied to a real utility or measured data. Their *timing* now follows forecast demand, but the dollar levels do not.
- The carbon signal is the **average** grid mix from the last 24 hours of EIA data (yesterday's pattern), not a forecast and not marginal emissions. If that data is unavailable, a labelled illustrative curve is used.
- Demand forecasts are validated with observed weather; real-time accuracy will be lower. The forecast's 90% band under-covers (about 75-79%) on the 2025-26 test period because PJM load has been growing. See [docs/METHODS.md](docs/METHODS.md) for results and limits.
- "Progress" entries are modelled plans that you log yourself, not metered savings.
- Rescheduling **moves** energy use; it doesn't reduce total kWh. Savings are in cost and CO2.
- The money view's monthly and yearly figures just multiply one day by 30 or 365.
- The money view still uses the static price table (it illustrates the status quo).
- The household has four appliances and doesn't model a full home.

## Troubleshooting

- *"Grid data isn't available"*: check `EIA_API_KEY`. If the API is down, a previously cached `grid_mix_cache.json` is used.
- *"SIMULATED data" badge*: live demand couldn't be fetched (no key, no network, or an API error). The reason is shown next to the badge.
- If `streamlit` or `pytest` fail with "bad interpreter" after moving the project folder, recreate the venv or use the `python -m ...` forms above. (This repo's older `venv/` was created at a previous path and is broken; `python3 -m venv .venv` makes a fresh one.)
