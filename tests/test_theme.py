"""Design tokens: config.toml must mirror ui/theme.py, and text/background pairs must meet WCAG AA."""

from pathlib import Path

import pytest

from ui import theme

AA_TEXT = 4.5  # normal text
AA_LARGE = 3.0  # large text and UI components


def _lum(hex_color: str) -> float:
    r, g, b = (int(hex_color.lstrip("#")[i : i + 2], 16) / 255 for i in (0, 2, 4))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@pytest.mark.parametrize("name,palette", [("plan", theme.PLAN), ("money", theme.MONEY)])
def test_palette_text_pairs_meet_aa(name, palette):
    for fg in (palette.ink, palette.muted, palette.primary, palette.secondary):
        for bg in (palette.background, palette.surface):
            assert contrast(fg, bg) >= AA_TEXT, f"{name}: {fg} on {bg} is {contrast(fg, bg):.2f}"
    assert contrast("#FFFFFF", palette.primary) >= AA_TEXT  # button label on the primary fill


def test_semantic_colors_are_readable_on_the_plan_background():
    for label, color in theme.SEMANTIC.items():
        assert contrast(color, theme.PLAN.background) >= AA_TEXT, label


def test_chart_data_colors_are_distinguishable_and_visible():
    assert contrast(theme.DATA_YOURS, theme.PLAN.background) >= AA_LARGE
    assert contrast(theme.DATA_NAIVE, theme.PLAN.background) >= AA_LARGE
    # Different lightness, so the pair survives color-vision differences (style differs too: dashed vs solid).
    assert abs(_lum(theme.DATA_YOURS) - _lum(theme.DATA_NAIVE)) > 0.08


def test_config_toml_mirrors_plan_tokens():
    tomllib = pytest.importorskip("tomllib")
    cfg = tomllib.loads((Path(__file__).resolve().parents[1] / ".streamlit" / "config.toml").read_text())["theme"]
    p = theme.PLAN
    assert (cfg["backgroundColor"], cfg["secondaryBackgroundColor"], cfg["textColor"], cfg["primaryColor"]) == (
        p.background, p.surface, p.ink, p.primary,
    )
    for key, value in theme.SEMANTIC.items():
        assert cfg[f"{key}Color"] == value
    assert cfg["baseRadius"] == theme.rem(theme.RADIUS_PX)
    assert cfg["headingFontSizes"] == [theme.rem(theme.TYPE_SCALE_PX[h]) for h in ("h1", "h2", "h3", "h4", "h5", "h6")]
    for family, url in theme.FONT_URLS.items():
        assert any(f"{family}:{url}" in cfg[k] for k in ("font", "headingFont", "codeFont")), family


def test_stylesheet_defines_every_token():
    css = theme.stylesheet()
    for i, px in enumerate(theme.SPACING_PX, start=1):
        assert f"--space-{i}: {px}px;" in css
    for name, px in theme.TYPE_SCALE_PX.items():
        assert f"--text-{name}: {px}px;" in css
    assert f"--color-primary: {theme.PLAN.primary};" in css
    assert css.count("{") == css.count("}") and css.startswith("<style>") and css.endswith("</style>")


def test_palette_swap_changes_only_palette_variables():
    plan, money = theme.stylesheet(theme.PLAN), theme.stylesheet(theme.MONEY)
    assert f"--color-primary: {theme.MONEY.primary};" in money and theme.PLAN.primary not in money
    assert "--space-4: 16px;" in plan and "--space-4: 16px;" in money
