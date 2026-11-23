"""'Follow the electron' explainer: generation -> transmission -> substation -> distribution -> home.

Pure HTML/CSS (no JavaScript), generated from the current grid state:
- demand level sets how many 'charge' dots flow along each link and how fast
- the peaker-plant chip lights up and its icon spins when the grid is elevated/strained
- fuel shares come from the current grid mix
Accessibility: Okabe-Ito palette, every state also has a text label, layout stacks vertically on
narrow screens, and `prefers-reduced-motion` freezes all motion into a static diagram.
"""

from __future__ import annotations

from dataclasses import dataclass
from html import escape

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
LEVEL_COLORS = {"normal": OKABE_ITO["green"], "elevated": OKABE_ITO["orange"], "strained": OKABE_ITO["vermillion"]}
LEVEL_LABELS = {"normal": "Normal", "elevated": "Elevated", "strained": "Strained"}

FUEL_LABELS = {
    "NG": "Natural gas", "NUC": "Nuclear", "COL": "Coal", "WND": "Wind", "SUN": "Solar",
    "WAT": "Hydro", "OIL": "Oil", "OTH": "Other", "GEO": "Geothermal", "UNK": "Unknown",
}
FUEL_COLORS = {
    "NG": OKABE_ITO["orange"], "NUC": OKABE_ITO["purple"], "COL": "#6b6b6b", "WND": OKABE_ITO["sky"],
    "SUN": OKABE_ITO["yellow"], "WAT": OKABE_ITO["blue"], "OIL": OKABE_ITO["vermillion"],
    "OTH": "#999999", "GEO": OKABE_ITO["green"], "UNK": "#999999",
}
MIN_DOTS, MAX_DOTS = 2, 9

# Plain-language copy for each stage of the journey, shared by the HTML diagram and the page sections.
TRANSMISSION_TEXT = (
    "High-voltage lines carry power long distances. Some energy is lost as heat (about 5% of all U.S. electricity, EIA)."
)
SUBSTATION_TEXT = "Transformers step the voltage down so it is safe for neighborhood lines."
DISTRIBUTION_TEXT = "Local lines and poles deliver it street by street."


@dataclass(frozen=True)
class ElectronState:
    demand_mw: float
    level: str  # normal | elevated | strained
    fraction: float  # 0..1 position toward the strained threshold
    mix_mwh: dict[str, float]  # fuel code -> MWh in the latest hour (may be empty)
    home_kw: float  # household load right now
    source: str  # live | cached


def dot_count(fraction: float) -> int:
    return round(MIN_DOTS + (MAX_DOTS - MIN_DOTS) * max(0.0, min(1.0, fraction)))


def flow_seconds(fraction: float) -> float:
    """Seconds for a dot to cross one link: faster flow = more demand (4.0 s calm -> 1.2 s strained)."""
    return 4.0 - 2.8 * max(0.0, min(1.0, fraction))


def peaker_active(level: str) -> bool:
    return level in ("elevated", "strained")


def top_fuels(mix_mwh: dict[str, float], n: int = 4) -> list[tuple[str, float]]:
    total = sum(v for v in mix_mwh.values() if v > 0)
    if total <= 0:
        return []
    ranked = sorted(((k, v / total) for k, v in mix_mwh.items() if v > 0), key=lambda kv: kv[1], reverse=True)
    return ranked[:n]


def _dots(fraction: float) -> str:
    n = dot_count(fraction)
    period = flow_seconds(fraction)
    spans = []
    for i in range(n):
        # Static (reduced-motion) position and animation phase are both spread evenly along the link.
        pos = (i + 0.5) / n
        spans.append(f'<span class="dot" style="--pos:{pos:.3f};--delay:-{pos * period:.2f}s"></span>')
    return "".join(spans)


def _link(fraction: float, label: str) -> str:
    return f'<div class="link" role="img" aria-label="{escape(label)}">{_dots(fraction)}</div>'


def electron_html(state: ElectronState) -> str:
    color = LEVEL_COLORS[state.level]
    period = flow_seconds(state.fraction)
    peaker_on = peaker_active(state.level)
    fuels = top_fuels(state.mix_mwh)
    fuel_rows = "".join(
        f'<li><span class="swatch" style="background:{FUEL_COLORS.get(code, "#999")}"></span>'
        f"{escape(FUEL_LABELS.get(code, code))} {share:.0%}</li>"
        for code, share in fuels
    ) or "<li>Fuel mix unavailable</li>"
    peaker_text = "Peaker plants: running" if peaker_on else "Peaker plants: standby"
    gw = state.demand_mw / 1000.0
    source_note = f"{state.source} data"

    stages = [
        ("Generation", "&#9889;", f'<ul class="fuels">{fuel_rows}</ul>'
         f'<div class="chip {"on" if peaker_on else ""}"><span class="spin" aria-hidden="true">&#9881;</span> {peaker_text}</div>'),
        ("Transmission", "&#127970;", TRANSMISSION_TEXT),
        ("Substation", "&#128268;", SUBSTATION_TEXT),
        ("Distribution", "&#128679;", DISTRIBUTION_TEXT),
        ("Your home", "&#127968;", f"Your household load right now: <b>{state.home_kw:.1f} kW</b>."),
    ]
    parts = []
    for i, (title, icon, body) in enumerate(stages):
        parts.append(f'<section class="stage"><div class="icon" aria-hidden="true">{icon}</div><h4>{title}</h4><div class="body">{body}</div></section>')
        if i < len(stages) - 1:
            parts.append(_link(state.fraction, f"Electricity flowing from {title} onward"))
    pipeline = "".join(parts)

    return f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
:root{{--c:{color};--period:{period:.2f}s;--ink:#1a1a1a;--bg:#ffffff;--card:#f4f6f8;--line:#c9d1d9}}
@media (prefers-color-scheme: dark){{:root{{--ink:#f0f0f0;--bg:#0e1117;--card:#1a1f29;--line:#3b4351}}}}
*{{box-sizing:border-box}}
body{{margin:0;padding:8px;font:15px/1.4 system-ui,sans-serif;color:var(--ink);background:var(--bg)}}
.banner{{display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center;margin-bottom:12px}}
.badge{{border:2px solid var(--c);border-radius:999px;padding:2px 12px;font-weight:700}}
.pipe{{display:flex;align-items:stretch;gap:0}}
.stage{{flex:1 1 0;min-width:0;min-height:230px;background:var(--card);border:2px solid var(--line);border-radius:14px;padding:16px 14px}}
.stage h4{{margin:6px 0 8px;font-size:17px}}
.icon{{font-size:34px}}
.body{{font-size:14px;line-height:1.5}}
.fuels{{list-style:none;margin:0 0 6px;padding:0}}
.swatch{{display:inline-block;width:12px;height:12px;border-radius:3px;margin-right:6px;border:1px solid var(--ink)}}
.chip{{display:inline-block;border:2px dashed var(--line);border-radius:8px;padding:2px 8px;font-weight:600}}
.chip.on{{border:2px solid var(--c);background:var(--c);color:#000}}
.spin{{display:inline-block}}
.chip.on .spin{{animation:spin 1s linear infinite}}
.link{{position:relative;flex:0 0 64px;margin:0 4px}}
.link::before{{content:"";position:absolute;left:0;right:6px;top:50%;height:8px;margin-top:-4px;background:var(--c);border-radius:4px;box-shadow:0 0 0 2px var(--bg),0 0 0 3px var(--ink)}}
.link::after{{content:"";position:absolute;right:-2px;top:50%;margin-top:-11px;border-left:14px solid var(--c);border-top:11px solid transparent;border-bottom:11px solid transparent;filter:drop-shadow(0 0 1px var(--ink))}}
.dot{{position:absolute;top:50%;left:0;width:14px;height:14px;margin:-7px 0 0 -7px;border-radius:50%;z-index:1;
  background:#fff;border:3px solid var(--ink);animation:flow var(--period) linear infinite;animation-delay:var(--delay)}}
@keyframes flow{{from{{left:0}}to{{left:calc(100% - 8px)}}}}
@keyframes flowy{{from{{top:0}}to{{top:calc(100% - 8px)}}}}
@keyframes spin{{to{{transform:rotate(360deg)}}}}
@media (max-width:760px){{
  .pipe{{flex-direction:column}}
  .stage{{flex:0 0 auto;min-height:0}}
  .link{{flex:0 0 52px;align-self:center;width:8px;margin:4px 0}}
  .link::before{{left:0;right:0;top:0;bottom:6px;width:auto;height:auto;margin:0}}
  .link::after{{left:50%;right:auto;top:auto;bottom:-2px;margin:0 0 0 -11px;border-left:11px solid transparent;border-right:11px solid transparent;border-top:14px solid var(--c);border-bottom:0}}
  .dot{{left:50%;top:0;margin:-7px 0 0 -7px;animation-name:flowy}}
}}
@media (prefers-reduced-motion: reduce){{
  .dot,.chip.on .spin{{animation:none}}
  .dot{{left:calc(var(--pos) * 100%)}}
  @media (max-width:760px){{.dot{{left:50%;top:calc(var(--pos) * 100%)}}}}
}}
.note{{font-size:12px;opacity:.8;margin-top:8px}}
</style></head><body>
<div class="banner">
  <span class="badge">Grid demand: {gw:,.1f} GW &middot; {LEVEL_LABELS[state.level]}</span>
  <span>More demand &rarr; more dots, flowing faster. Reduced-motion setting: shown as a static diagram.</span>
</div>
<div class="pipe">{pipeline}</div>
<div class="note">Source: {escape(source_note)}. Dots are illustrative: they show relative demand, not individual electrons or real flows.</div>
</body></html>"""
