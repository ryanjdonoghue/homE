"""Deterministic financial and environmental impact of a schedule change.

Turns an hourly load curve plus grid data into concrete numbers — dollars
and pounds of CO2 — so narrate.py has real figures to explain instead of
having to reason about impact from raw curves itself.
"""

# Direct (stack) CO2 per MWh generated, by EIA fuel code: coefficient x heat rate, both published by EIA.
#   CO2 coefficients, lb CO2 per million Btu: EIA "Carbon Dioxide Emission Coefficients" (release 2024-09-18,
#     from the EPA greenhouse gas inventory, 2022 data): https://www.eia.gov/environment/emissions/co2_vol_mass.php
#   Heat rates, Btu per kWh: EIA Electric Power Annual, Table 8.1, 2025 averages for utility and independent
#     producer plants: https://www.eia.gov/electricity/annual/html/epa_08_01.html
# lb/MWh = (lb CO2 per million Btu) x (million Btu per MWh), so coal 211.63 x 10.647 = 2,253.
CO2_LB_PER_MMBTU = {"COL": 211.63, "NG": 116.65, "OIL": 163.45}  # coal (all types), natural gas, distillate fuel oil
HEAT_RATE_BTU_PER_KWH = {"COL": 10_647, "NG": 7_781, "OIL": 10_969}  # coal, natural gas, petroleum
EMISSIONS_LB_PER_MWH = {fuel: CO2_LB_PER_MMBTU[fuel] * HEAT_RATE_BTU_PER_KWH[fuel] / 1000 for fuel in CO2_LB_PER_MMBTU}
# Generation with no combustion: no direct CO2. This is stack emissions only, not lifecycle (construction, mining).
EMISSIONS_LB_PER_MWH.update({"NUC": 0.0, "WAT": 0.0, "SUN": 0.0, "WND": 0.0, "SNB": 0.0, "WNB": 0.0})
# Codes with no published factor in the sources above ("other" mixes biomass, waste and more; storage re-sells
# energy that was already counted when it was generated). They are left out of the average, not guessed at, and
# core/hourly_context.py reports how much of each hour they were. In PJM they are a few percent of generation.

# Illustrative residential time-of-use rate, $/kWh, one value per hour of day.
RATE_USD_PER_KWH = [
    0.12, 0.12, 0.12, 0.12, 0.12, 0.12,  # 12am-6am: off-peak
    0.14, 0.16, 0.18, 0.18, 0.18, 0.18,  # 6am-12pm: mid-peak
    0.18, 0.18, 0.18, 0.20, 0.28, 0.34,  # 12pm-6pm: rising toward peak
    0.38, 0.38, 0.34, 0.28, 0.20, 0.14,  # 6pm-12am: evening peak
]


def _carbon_intensity_lb_per_kwh(mix: dict) -> float:
    """Generation-weighted average grid carbon intensity (lb CO2 per kWh) for one hour's fuel mix, over the
    fuels that have a published factor. Codes without one are left out of both the numerator and the weights."""
    counted = {fuel: mwh for fuel, mwh in mix.items() if fuel in EMISSIONS_LB_PER_MWH and mwh > 0}
    total_mwh = sum(counted.values())
    if total_mwh <= 0:
        return 0.0
    return sum(EMISSIONS_LB_PER_MWH[fuel] * mwh for fuel, mwh in counted.items()) / total_mwh / 1000.0


def uncounted_share(mix: dict) -> float:
    """Fraction of an hour's generation whose fuel has no published factor (so it was left out of the average)."""
    total = sum(mwh for mwh in mix.values() if mwh > 0)
    left_out = sum(mwh for fuel, mwh in mix.items() if mwh > 0 and fuel not in EMISSIONS_LB_PER_MWH)
    return left_out / total if total > 0 else 0.0


def hourly_carbon_intensity(mix_by_hour: dict) -> list[float]:
    """A 24-entry lb-CO2-per-kWh curve, one value per hour of day."""
    return [_carbon_intensity_lb_per_kwh(mix_by_hour.get(hour, {})) for hour in range(24)]


def financial_impact(
    baseline_kwh_by_hour: list[float],
    modified_kwh_by_hour: list[float],
    rates: list[float],
) -> dict:
    """Dollar cost of each schedule under an hourly rate curve (the app passes the day's curve, shaped by
    forecast demand: see demand/pricing.py and core/hourly_context.py), and the savings."""
    baseline_cost = sum(kwh * rate for kwh, rate in zip(baseline_kwh_by_hour, rates))
    modified_cost = sum(kwh * rate for kwh, rate in zip(modified_kwh_by_hour, rates))
    return {
        "baseline_cost_usd": baseline_cost,
        "modified_cost_usd": modified_cost,
        "savings_usd": baseline_cost - modified_cost,
    }


def environmental_impact(
    baseline_kwh_by_hour: list[float],
    modified_kwh_by_hour: list[float],
    carbon_intensity_lb_per_kwh: list[float],
) -> dict:
    """Pounds of CO2 attributable to each schedule, and the reduction."""
    baseline_lb = sum(kwh * lb for kwh, lb in zip(baseline_kwh_by_hour, carbon_intensity_lb_per_kwh))
    modified_lb = sum(kwh * lb for kwh, lb in zip(modified_kwh_by_hour, carbon_intensity_lb_per_kwh))
    return {
        "baseline_co2_lb": baseline_lb,
        "modified_co2_lb": modified_lb,
        "co2_reduction_lb": baseline_lb - modified_lb,
    }
