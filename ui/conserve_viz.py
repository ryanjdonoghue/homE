"""'Follow the electron' page copy and colors: stage text, stress-level labels, fuel colors."""

# Okabe & Ito (2008) color-blind-safe palette.
OKABE_ITO = {
    "orange": "#E69F00",
    "sky": "#56B4E9",
    "green": "#009E73",
    "yellow": "#F0E442",
    "blue": "#0072B2",
    "vermillion": "#D55E00",
    "purple": "#CC79A7",
    "black": "#000000",
}
LEVEL_LABELS = {"normal": "Normal", "elevated": "Elevated", "strained": "Strained"}

FUEL_COLORS = {
    "NG": OKABE_ITO["orange"], "NUC": OKABE_ITO["purple"], "COL": "#6b6b6b", "WND": OKABE_ITO["sky"],
    "SUN": OKABE_ITO["yellow"], "WAT": OKABE_ITO["blue"], "OIL": OKABE_ITO["vermillion"],
    "OTH": "#999999", "GEO": OKABE_ITO["green"], "UNK": "#999999",
}

# Plain-language copy for each stage of the journey, shown on the page sections.
TRANSMISSION_TEXT = (
    "High-voltage lines carry power long distances. Some energy is lost as heat (about 5% of all U.S. electricity, EIA)."
)
SUBSTATION_TEXT = "Transformers step the voltage down so it is safe for neighborhood lines."
DISTRIBUTION_TEXT = "Local lines and poles deliver it street by street."


def peaker_active(level: str) -> bool:
    return level in ("elevated", "strained")
