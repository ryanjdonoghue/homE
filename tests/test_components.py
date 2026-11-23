"""Custom components: every tw- class they use must be compiled, and user-visible text must be escaped."""

import re
from pathlib import Path

import pytest

from ui import components, theme
from test_theme import AA_TEXT, contrast

ROOT = Path(__file__).resolve().parents[1]


def _used_classes() -> set[str]:
    return set(re.findall(r"tw-[A-Za-z0-9.:_-]+", (ROOT / "ui" / "components.py").read_text()))


def test_every_class_used_is_in_the_compiled_css():
    css = theme.tailwind_css()
    assert css, "ui/styles/tailwind.css is missing: run `npm run build:css`"
    for name in _used_classes():
        escaped = name.replace(".", r"\.").replace(":", r"\:")
        assert f".{escaped}" in css, f"{name} is not in tailwind.css: run `npm run build:css`"


def test_compiled_css_is_prefixed_and_has_no_reset():
    css = theme.tailwind_css()
    for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        if not selector.strip().startswith("."):  # anything not a tw- class must only define --tw- variables
            decls = [d for d in body.split(";") if d.strip()]
            assert all(d.strip().startswith("--tw-") for d in decls), f"Preflight leaked: {selector.strip()}"
    assert "var(--space-" in css and "var(--color-primary)" in css  # tokens, not hard-coded values


@pytest.fixture
def captured(monkeypatch):
    out = []
    monkeypatch.setattr(components.st, "html", lambda body, **kw: out.append(body))
    return out


def test_section_header_escapes_text_and_marks_chip_decorative(captured):
    components.section_header("<script>alert(1)</script>", eyebrow="A & B", step=2)
    html = captured[0]
    assert "<script>" not in html and "&lt;script&gt;" in html and "A &amp; B" in html
    assert 'aria-hidden="true">2</span>' in html and "<h2" in html


def test_source_badge_keeps_a_text_label_for_each_source(captured):
    components.source_badge("live", "Live data", "from the EIA")
    components.source_badge("cached", "Cached data", "saved copy", note="API down <b>")
    assert "Live data" in captured[0] and "tw-bg-tint-live" in captured[0]
    assert "Cached data" in captured[1] and "tw-bg-tint-cached" in captured[1] and "&lt;b&gt;" in captured[1]


def test_status_pill_text_is_readable_on_its_tint():
    for tint in (theme.TINT_LIVE, theme.TINT_CACHED):
        assert contrast(theme.PLAN.ink, tint) >= AA_TEXT
        assert contrast(theme.PLAN.muted, tint) >= AA_TEXT


def test_stage_position_marks_first_middle_and_last():
    assert [components.stage_position(n, 5) for n in range(1, 6)] == ["first", "mid", "mid", "mid", "last"]


def test_status_pill_states_are_distinguishable_by_text_and_glyph(captured):
    components.status_pill("Peaker plants: running", True)
    components.status_pill("Peaker plants: standby", False)
    assert "&#9650;" in captured[0] and "tw-bg-tint-cached" in captured[0] and "running" in captured[0]
    assert "&#9675;" in captured[1] and "tw-bg-surface" in captured[1] and "standby" in captured[1]
