"""Unit tests for JinjaHTMLRenderer and interactive HTML templates (Phase 5.1)."""

from __future__ import annotations

import re

import pytest

from lecture_helper.adapters.rendering.html_renderer import THEMES, JinjaHTMLRenderer
from lecture_helper.domain.errors import RenderingFailedError, TemplateNotAllowedError
from lecture_helper.domain.interfaces import DocumentRenderer
from lecture_helper.domain.models import OutputFormat

SAMPLE_MARKDOWN = """\
# Microeconomics

**Unit:** Unit 2
**Topic:** Supply and Demand

::: summary
| Variable | Meaning |
| --- | --- |
| P | Price |

$$
Q_d = a - bP
$$
:::

## Market Equilibrium

Equilibrium occurs where quantity demanded equals quantity supplied.

::: key Core Rule
- Price adjusts until excess demand is zero.
:::

::: warn Common Pitfall
- Do not confuse a shift in demand with movement along the curve.
:::

::: example extra
Imagine a coffee shop raising prices during a rainy morning rush.
:::

::: diagram "Supply and Demand"
<svg viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg">
  <line x1="10" y1="90" x2="90" y2="10" stroke="currentColor" />
</svg>
:::

## Elasticity

Inline formula \\(E_d = \\frac{\\Delta Q}{\\Delta P}\\) measures responsiveness.
"""


def test_html_renderer_conforms_to_document_renderer_protocol() -> None:
    renderer = JinjaHTMLRenderer()
    assert isinstance(renderer, DocumentRenderer)


def test_render_produces_self_contained_html_with_expected_markers() -> None:
    renderer = JinjaHTMLRenderer()
    raw = renderer.render(SAMPLE_MARKDOWN, "default", OutputFormat.html)
    assert isinstance(raw, bytes)
    html = raw.decode("utf-8")

    # Self-contained: zero external script/stylesheet CDN dependencies.
    assert "<script src=" not in html
    assert "<link " not in html
    assert "https://" not in html.split("<article", maxsplit=1)[0]
    assert "http://" not in html.split("<article", maxsplit=1)[0]

    # Document metadata and semantic blocks rendered.
    assert "<!DOCTYPE html>" in html
    assert "Microeconomics" in html
    assert "Unit 2" in html
    assert "Supply and Demand" in html
    assert 'class="callout key"' in html
    assert 'class="callout warn"' in html
    assert 'class="callout example extra"' in html
    assert "<svg " in html
    assert "<figcaption>Supply and Demand</figcaption>" in html


def test_interactive_feature_hooks_and_localstorage_present() -> None:
    renderer = JinjaHTMLRenderer()
    html = renderer.render(SAMPLE_MARKDOWN, "default", OutputFormat.html).decode("utf-8")

    # TOC + ScrollSpy + reading progress bar with matching Phase 3 heading anchors.
    assert 'id="reading-progress-bar"' in html
    assert 'href="#market-equilibrium"' in html
    assert 'id="market-equilibrium"' in html
    assert 'href="#elasticity"' in html
    assert 'id="elasticity"' in html

    # "Solo lo esencial" toggle.
    assert "Solo lo esencial" in html
    assert 'id="essentials-toggle"' in html
    assert "body.essentials-only .extra" in html

    # Client-side search.
    assert 'id="search-input"' in html
    assert 'id="search-count"' in html
    assert 'id="search-prev"' in html
    assert 'id="search-next"' in html
    assert "search-hit" in html

    # Theme switcher (all 4 themes) + font scaling + localStorage persistence.
    for theme in THEMES:
        assert f'data-theme="{theme}"' in html
        assert f'data-theme-choice="{theme}"' in html
    assert 'id="font-decrease"' in html
    assert 'id="font-increase"' in html
    assert "localStorage" in html

    # Extensible domain widget hook.
    assert "data-widget" in html
    assert "formula-calculator" in html
    assert "window.LectureWidgets" in html


def test_bilingual_controls_enabled_only_when_bilingual_blocks_present() -> None:
    renderer = JinjaHTMLRenderer()
    mono_html = renderer.render(SAMPLE_MARKDOWN, "default", OutputFormat.html).decode("utf-8")
    assert 'data-bilingual-choice="primary"' not in mono_html

    bilingual_md = (
        SAMPLE_MARKDOWN
        + '\n<div data-lang-primary="es">Oferta</div>'
        + '<div data-lang-secondary="en">Supply</div>\n'
    )
    bi_html = renderer.render(bilingual_md, "default", OutputFormat.html).decode("utf-8")
    assert 'data-bilingual-view="parallel"' in bi_html
    assert 'data-bilingual-choice="primary"' in bi_html
    assert 'data-bilingual-choice="secondary"' in bi_html
    assert 'data-lang-primary="es"' in bi_html
    assert 'data-lang-secondary="en"' in bi_html


def test_sanitizer_strips_malicious_payloads_inside_markdown() -> None:
    renderer = JinjaHTMLRenderer()
    adversarial_md = (
        SAMPLE_MARKDOWN
        + '\n<script>alert("xss")</script>'
        + '\n<iframe src="https://evil.example"></iframe>'
        + '\n<svg onload="alert(1)"><circle cx="5" cy="5" r="4" /></svg>\n'
    )
    html = renderer.render(adversarial_md, "default", OutputFormat.html).decode("utf-8")
    assert 'alert("xss")' not in html
    assert "<iframe" not in html
    assert "onload=" not in html
    assert '<circle cx="5" cy="5" r="4"' in html


def test_print_template_defaults_to_paper_theme() -> None:
    renderer = JinjaHTMLRenderer()
    html = renderer.render(SAMPLE_MARKDOWN, "print", OutputFormat.html).decode("utf-8")
    assert '<html lang="en" data-theme="paper">' in html


def test_path_traversal_template_name_rejected() -> None:
    renderer = JinjaHTMLRenderer()
    with pytest.raises(TemplateNotAllowedError) as exc_info:
        renderer.render(SAMPLE_MARKDOWN, "../../etc/passwd", OutputFormat.html)
    assert exc_info.value.code == "template_not_allowed"


def test_html_renderer_rejects_pdf_output_format() -> None:
    renderer = JinjaHTMLRenderer()
    with pytest.raises(RenderingFailedError) as exc_info:
        renderer.render(SAMPLE_MARKDOWN, "default", OutputFormat.pdf)
    assert exc_info.value.code == "unsupported_output_format"


def test_print_css_contract() -> None:
    renderer = JinjaHTMLRenderer()
    html = renderer.render(SAMPLE_MARKDOWN, "default", OutputFormat.html).decode("utf-8")

    match = re.search(r"@media print\s*\{(.*)\}\s*</style>", html, re.DOTALL)
    assert match is not None, "@media print block missing from rendered HTML"
    print_css = match.group(1)

    assert "display: none !important" in print_css
    assert ".sidebar" in print_css
    assert ".toolbar" in print_css
    assert "break-inside: avoid" in print_css
    assert ".formula" in print_css
    assert "table" in print_css
    assert ".callout" in print_css
    assert "#ffffff" in print_css
