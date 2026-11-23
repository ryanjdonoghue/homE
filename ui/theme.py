"""Design tokens: the single source of truth for color, type, and spacing.

`.streamlit/config.toml` mirrors the Plan palette (Streamlit reads it before any Python runs);
`tests/test_theme.py` fails if the two drift apart or if a text/background pair falls below WCAG AA.

Sage is decorative only (fills, borders): it does not have enough contrast to carry text.
"""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Palette:
    background: str  # page
    surface: str  # cards, secondary background
    ink: str  # body text
    muted: str  # secondary text
    primary: str  # headings, buttons, links
    secondary: str  # supporting accent for text-safe use (rust / moss variants)
    decorative: str  # fills and borders only; never text


# Plan page: earthy greens on pale yellow.
PLAN = Palette(
    background="#FAF6E3",
    surface="#F1EBC9",
    ink="#1F2A1C",
    muted="#5B6650",
    primary="#4F6F3A",
    secondary="#3F5A2C",
    decorative="#8FA876",
)

# Money view ("the adversary"): same warm background, dark red primary.
MONEY = Palette(
    background="#FAF6E3",
    surface="#F4E9D2",
    ink="#2A1514",
    muted="#5E4A3F",
    primary="#7A1F1F",
    secondary="#A4492F",
    decorative="#C98A78",
)

# Streamlit's semantic colors (warning/success/info tints and metric deltas), tuned to the earthy palette.
SEMANTIC = {
    "red": "#A32A22",
    "orange": "#8F5A12",
    "yellow": "#7A6A0E",
    "green": "#3F6B2E",
    "blue": "#2B5F7A",
    "violet": "#5E4B8B",
    "gray": "#6B6F60",
}

# Data colors for the load charts: separate from brand so meaning survives either page's palette and
# colorblind viewers. Naive is a neutral warm gray (drawn dashed); yours is a solid forest green.
DATA_NAIVE = "#7A7568"
DATA_YOURS = "#2F5D2A"

def blend(foreground: str, background: str, alpha: float) -> str:
    """`foreground` at `alpha` opacity over `background`, as an opaque hex (so contrast is checkable and stable)."""
    fg, bg = (tuple(int(c.lstrip("#")[i : i + 2], 16) for i in (0, 2, 4)) for c in (foreground, background))
    return "#" + "".join(f"{round(alpha * f + (1 - alpha) * b):02X}" for f, b in zip(fg, bg))


# Soft fills for status pills: the semantic color at 14% over the page background.
TINT_LIVE = blend(SEMANTIC["green"], PLAN.background, 0.14)
TINT_CACHED = blend(SEMANTIC["orange"], PLAN.background, 0.14)

# Fonts (Google Fonts; weights listed are the ones the app uses).
FONT_HEADING = "Barlow Condensed"
FONT_BODY = "IBM Plex Sans"
FONT_MONO = "IBM Plex Mono"
FONT_URLS = {
    FONT_HEADING: "https://fonts.googleapis.com/css2?family=Barlow+Condensed:wght@500;600;700&display=swap",
    FONT_BODY: "https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600&display=swap",
    FONT_MONO: "https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500&display=swap",
}

# Spacing scale in px (4px base). Tailwind and the CSS variables use the same steps.
SPACING_PX = (4, 8, 12, 16, 24, 32, 48, 64)

# Type scale in px: h6 ... h1, plus body. Streamlit takes these as rem (px / 16).
TYPE_SCALE_PX = {"h6": 14, "h5": 16, "h4": 18, "h3": 22, "h2": 28, "h1": 36}
BODY_PX = 16
RADIUS_PX = 8


def rem(px: int) -> str:
    return f"{px / 16:g}rem"


def css_variables(palette: Palette = PLAN) -> str:
    """The tokens as CSS custom properties, for custom HTML components and the rules below."""
    lines = [f"--space-{i}: {px}px;" for i, px in enumerate(SPACING_PX, start=1)]
    lines += [f"--text-{name}: {px}px;" for name, px in TYPE_SCALE_PX.items()]
    lines += [
        f"--text-body: {BODY_PX}px;",
        f"--radius: {RADIUS_PX}px;",
        f'--font-heading: "{FONT_HEADING}", sans-serif;',
        f'--font-body: "{FONT_BODY}", sans-serif;',
        f'--font-mono: "{FONT_MONO}", monospace;',
        f"--color-background: {palette.background};",
        f"--color-surface: {palette.surface};",
        f"--color-ink: {palette.ink};",
        f"--color-muted: {palette.muted};",
        f"--color-primary: {palette.primary};",
        f"--color-secondary: {palette.secondary};",
        f"--color-decorative: {palette.decorative};",
        f"--data-naive: {DATA_NAIVE};",
        f"--data-yours: {DATA_YOURS};",
        f"--tint-live: {TINT_LIVE};",
        f"--tint-cached: {TINT_CACHED};",
    ]
    lines += [f"--sem-{name}: {color};" for name, color in SEMANTIC.items()]
    return ":root {\n  " + "\n  ".join(lines) + "\n}"


# Type rules for Streamlit's own elements. Colors and fonts come from config.toml; this adds what the
# theme can't express: monospace tabular numerals for figures, and the small-text step for captions.
TYPE_RULES = """
[data-testid="stMetricValue"], [data-testid="stMetricDelta"], [data-testid="stTable"] td {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
}
/* Streamlit dims captions with opacity: 0.6, which drops them below AA contrast; the muted color does that job. */
[data-testid="stMetricLabel"], [data-testid="stCaptionContainer"] {
  font-size: var(--text-h6); color: var(--color-muted); opacity: 1;
}
"""


# Extra rules for a page whose primary color differs from config.toml's (the Money view). Streamlit's theme is
# global and its colors are not CSS variables, so the elements that carry the primary color are restyled here.
ACCENT_RULES = """
[data-testid="stHeading"] :is(h1, h2, h3, h4, h5, h6) { color: var(--color-primary); }
[data-testid="stMainBlockContainer"] hr { border-color: var(--color-decorative); }
[data-testid="stCheckbox"] label:has(input:checked) > div:first-of-type { background-color: var(--color-primary); }
"""


# Page rhythm. Sections are 48px apart (space-7), their blocks 24px (space-5), a block's own elements 12px
# (space-3). Attribute selectors are doubled so they win over Streamlit's own gap rules regardless of order.
LAYOUT_RULES = """
[data-testid="stMainBlockContainer"] {
  max-width: 1120px;
  padding: var(--space-7) var(--space-6) var(--space-8);
}
[class*="st-key-section-"][class*="st-key-section-"] { gap: var(--space-5); margin-top: var(--space-7); }
[class*="st-key-block-"][class*="st-key-block-"] { gap: var(--space-3); }
/* Electron page: a vertical rail (the electron's path) runs behind the numbered chips, with an arrowhead above each
   chip. --rail-chip-center is the chip's centre measured from the top of a stage (header padding + half its height; measured in the browser). */
[class*="st-key-stage-"][class*="st-key-stage-"] {
  --rail-chip-center: 45px;
  position: relative; padding-left: var(--space-7); margin-top: var(--space-6);
}
[class*="st-key-stage-first-"][class*="st-key-stage-first-"] { margin-top: 0; }
[class*="st-key-stage-"] > :first-child { margin-left: calc(-1 * var(--space-7)); }
[class*="st-key-stage-"]::before {
  content: ""; position: absolute; left: calc(var(--space-4) - 1px); width: 2px; background: var(--color-primary);
  top: 0; bottom: calc(-1 * (var(--space-4) + var(--space-6)));
}
[class*="st-key-stage-first-"]::before { top: var(--rail-chip-center); }
[class*="st-key-stage-last-"]::before { bottom: calc(100% - var(--rail-chip-center)); }
[class*="st-key-stage-mid-"]::after, [class*="st-key-stage-last-"]::after {
  content: ""; position: absolute; top: 8px; left: calc(var(--space-4) - 6px); width: 12px; height: 12px;
  border-style: solid; border-width: 0 2px 2px 0; border-color: var(--color-primary); transform: rotate(45deg);
}
/* Phones: 16px gutters (not 32) and tighter section spacing, so the column isn't squeezed. */
@media (max-width: 640px) {
  [data-testid="stMainBlockContainer"] { padding: var(--space-6) var(--space-4) var(--space-7); }
  [class*="st-key-section-"][class*="st-key-section-"] { margin-top: var(--space-6); }
  [data-testid="stMetricValue"] { font-size: var(--text-h2); }
}
/* Toggles: a 32px-tall target (the label alone is about 21px), above WCAG 2.2's 24px minimum. */
[data-testid="stCheckbox"] label { min-height: var(--space-6); align-items: center; }
/* Page links: the page's primary color, aligned with the text above (the anchor adds its own left padding). */
a[data-testid="stPageLink-NavLink"], a[data-testid="stPageLink-NavLink"] * { color: var(--color-primary); font-weight: 600; }
a[data-testid="stPageLink-NavLink"] { padding-left: 0; }
/* Money view: the "what's missing" commentary is a callout with a rule in the page's primary color. */
[class*="st-key-reveal-"][class*="st-key-reveal-"] {
  border-left: 4px solid var(--color-primary);
  background: var(--color-surface);
  padding: var(--space-4) var(--space-5);
  border-radius: 0 var(--radius) var(--radius) 0;
}
/* Option cards: equal height across the row, with the Apply button pinned to the bottom. */
[data-testid="stHorizontalBlock"]:has([class*="st-key-option-"]) { align-items: stretch; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-option-"]) > [data-testid="stColumn"] { display: flex; flex-direction: column; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-option-"]) > [data-testid="stColumn"] > * { flex: 1 1 auto; }
[class*="st-key-option-"][class*="st-key-option-"] {
  height: 100%; background: var(--color-surface); padding: var(--space-4); gap: var(--space-3);
}
[class*="st-key-option-"] [class*="st-key-apply-"] { margin-top: auto; }
/* Keep running text to a readable measure now that the page is wide. */
[data-testid="stMainBlockContainer"] [data-testid="stMarkdownContainer"] p,
[data-testid="stMainBlockContainer"] [data-testid="stCaptionContainer"] { max-width: 72ch; }
"""

TAILWIND_CSS = Path(__file__).parent / "styles" / "tailwind.css"


def tailwind_css() -> str:
    """The compiled, tw--prefixed utilities used by ui/components.py (rebuild with `npm run build:css`)."""
    try:
        return TAILWIND_CSS.read_text()
    except OSError:
        return ""  # the app still works; custom components just render unstyled


def stylesheet(palette: Palette = PLAN, accents: bool = False) -> str:
    return (
        f"<style>\n{css_variables(palette)}\n{TYPE_RULES}{LAYOUT_RULES}{ACCENT_RULES if accents else ''}\n{tailwind_css()}</style>"
    )


def inject_theme(palette: Palette = PLAN, accents: bool = False) -> None:
    """Add the design-token variables and type rules to the page. Call once per script run; a later call
    (a page passing MONEY, accents=True) overrides the variables and primary-colored elements set before it."""
    import streamlit as st

    st.html(stylesheet(palette, accents))
