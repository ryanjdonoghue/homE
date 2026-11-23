"""Custom HTML components styled with Tailwind utilities (the `tw-` classes compiled into styles/tailwind.css).

Preflight is off, so borders need an explicit `tw-border-solid` (and `tw-border-0` before single-side widths).
Only a few things are worth building by hand (the electron page's rail is CSS in theme.py); everything else stays a native Streamlit widget, themed in
ui/theme.py. After adding or changing a class here, run `npm run build:css`; tests/test_components.py fails
if a class used below is missing from the compiled file.
"""

from contextlib import contextmanager
from html import escape

import streamlit as st


def section_header(title: str, *, eyebrow: str | None = None, step: int | None = None) -> None:
    """A page section heading: optional numbered chip, small uppercase eyebrow (room or scope), then the title."""
    chip = (
        f'<span class="tw-flex tw-shrink-0 tw-items-center tw-justify-center tw-w-6 tw-h-6 tw-rounded-full '
        f'tw-relative tw-z-10 tw-bg-primary tw-text-white tw-font-mono tw-text-h5 tw-font-medium" aria-hidden="true">{int(step)}</span>'
        if step is not None
        else ""
    )
    eyebrow_html = (
        f'<p class="tw-m-0 tw-font-body tw-text-h6 tw-font-medium tw-uppercase tw-tracking-widest tw-text-muted">'
        f"{escape(eyebrow)}</p>"
        if eyebrow
        else ""
    )
    st.html(
        f'<header class="tw-flex tw-items-center tw-gap-4 tw-pt-4 tw-pb-2">{chip}'
        f'<div class="tw-min-w-0">{eyebrow_html}'
        f'<h2 class="tw-m-0 tw-font-heading tw-text-h2 tw-font-semibold tw-leading-tight tw-text-ink">{escape(title)}</h2>'
        f"</div></header>"
    )


def source_badge(source: str, label: str, detail: str, note: str = "") -> None:
    """Where the demand data came from. Text and glyph carry the meaning, color only reinforces it."""
    live = source == "live"
    glyph = "&#9679;" if live else "&#9680;"  # filled / half-filled circle
    tone = "tw-bg-tint-live tw-border-sem-green" if live else "tw-bg-tint-cached tw-border-sem-orange"
    extra = f" ({escape(note)})" if note else ""
    st.html(
        f'<div class="tw-flex tw-flex-wrap tw-items-center tw-gap-2">'
        f'<span class="tw-inline-flex tw-items-center tw-gap-2 tw-rounded-full tw-border tw-border-solid tw-px-3 tw-py-1 tw-font-body '
        f'tw-text-h6 tw-font-medium tw-text-ink {tone}"><span aria-hidden="true">{glyph}</span>{escape(label)}</span>'
        f'<span class="tw-font-body tw-text-h6 tw-text-muted">{escape(detail)}{extra}</span></div>'
    )


def block_label(text: str) -> None:
    """The second level of hierarchy: a labelled block inside a section (Optimize, Fine-tune, Impact...)."""
    st.html(
        f'<h3 class="tw-m-0 tw-font-heading tw-text-h4 tw-font-semibold tw-leading-tight tw-text-primary">'
        f"{escape(text)}</h3>"
    )


@contextmanager
def section(key: str):
    """A page section. Its keyed container gets 48px above and 24px between its blocks (see theme.LAYOUT_RULES)."""
    with st.container(key=f"section-{key}"):
        yield


@contextmanager
def block(key: str, label: str, hint: str | None = None):
    """A labelled group inside a section, with 12px between its own elements."""
    with st.container(key=f"block-{key}"):
        block_label(label)
        if hint:
            st.caption(hint)  # a caption, not HTML, so markdown in the hint text renders
        yield


def fuel_legend(items: list[tuple[str, float, str]]) -> None:
    """Swatch + name + percent for each fuel. The percent is printed, so the bar isn't the only way to read it."""
    chips = "".join(
        f'<div role="listitem" class="tw-flex tw-items-center tw-gap-2">'
        f'<span class="tw-block tw-w-3 tw-h-3 tw-rounded-none tw-border tw-border-solid tw-border-ink" '
        f'style="background:{escape(color)}" aria-hidden="true"></span>'
        f'<span class="tw-font-body tw-text-h6 tw-text-ink">{escape(label)}</span>'
        f'<span class="tw-font-mono tw-text-h6 tw-text-muted">{share:.0%}</span></div>'
        for label, share, color in items
    )
    st.html(f'<div role="list" class="tw-flex tw-flex-wrap tw-gap-x-5 tw-gap-y-2">{chips}</div>')


def status_pill(text: str, active: bool) -> None:
    """A small state pill (e.g. peaker plants running / standby). The glyph and words carry the state, not color."""
    tone = "tw-bg-tint-cached tw-border-sem-orange" if active else "tw-bg-surface tw-border-decorative"
    glyph = "&#9650;" if active else "&#9675;"  # filled triangle / open circle
    st.html(
        f'<span class="tw-inline-flex tw-items-center tw-gap-2 tw-rounded-full tw-border tw-border-solid tw-px-3 tw-py-1 '
        f'tw-font-body tw-text-h6 tw-font-medium tw-text-ink {tone}"><span aria-hidden="true">{glyph}</span>{escape(text)}</span>'
    )


def stage_position(step: int, total: int) -> str:
    return "first" if step == 1 else "last" if step == total else "mid"


@contextmanager
def stage(step: int, total: int, title: str, *, eyebrow: str | None = None, key: str):
    """One stop on the electron's path. The keyed container carries the vertical rail (theme.LAYOUT_RULES)."""
    with st.container(key=f"stage-{stage_position(step, total)}-{key}"):
        section_header(title, eyebrow=eyebrow, step=step)
        yield
