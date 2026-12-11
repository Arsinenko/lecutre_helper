"""Directive dialect rendering tests (contract Markdown -> HTML)."""

import re

from lecture_helper.adapters.rendering.markdown_dialect import (
    build_dialect_markdown,
    slugify_heading,
)


def render(markdown: str) -> str:
    rendered: object = build_dialect_markdown().render(markdown)
    assert isinstance(rendered, str)
    return rendered


def test_key_directive_renders_callout() -> None:
    html = render("::: key Core rule\n- First rule\n- Second rule\n:::\n")
    assert '<div class="callout key">' in html
    assert "<li>First rule</li>" in html
    assert "<li>Second rule</li>" in html


def test_warn_directive_renders_callout() -> None:
    html = render("::: warn\n- Be careful\n:::\n")
    assert '<div class="callout warn">' in html
    assert "<li>Be careful</li>" in html


def test_example_and_extra_classes() -> None:
    html = render("::: example extra\nAn analogy\n:::\n")
    assert '<div class="callout example extra">' in html
    plain = render("::: example\nAn analogy\n:::\n")
    assert '<div class="callout example">' in plain
    assert "extra" not in plain
    bare = render("::: extra\nStripped content\n:::\n")
    assert '<div class="callout extra">' in bare


def test_table_directive_renders_figure_with_caption() -> None:
    html = render('::: table "Trade-offs"\n| Option | Cost |\n|---|---|\n| A | 1 |\n:::\n')
    assert '<figure class="figure figure--table">' in html
    assert "<table>" in html
    assert "<th>Option</th>" in html
    assert "<figcaption>Trade-offs</figcaption>" in html


def test_diagram_directive_keeps_svg_and_caption() -> None:
    svg = '<svg viewBox="0 0 10 10"><path d="M0 0 L10 10"></path></svg>'
    html = render(f'::: diagram "Supply curve"\n{svg}\n:::\n')
    assert '<figure class="figure figure--diagram">' in html
    assert svg in html
    assert "<figcaption>Supply curve</figcaption>" in html


def test_math_renders_static_spans_without_cdn() -> None:
    html = render("$$\nE = mc^2\n$$\n\n\\( x^2 \\) inline\n")
    assert '<div class="formula formula--display">E = mc^2</div>' in html
    assert '<span class="formula formula--inline"> x^2 </span>' in html
    assert "http" not in html  # zero CDN, zero external references
    assert "<script" not in html


def test_heading_anchors_use_shared_slugify() -> None:
    html = render("## Consumer Choice\n")
    assert '<h2 id="consumer-choice">' in html
    assert slugify_heading("Consumer Choice") == "consumer-choice"


def test_slugify_stays_inside_anchor_pattern() -> None:
    slug = slugify_heading("Hello, World! (Unit 2)")
    assert re.fullmatch(r"[a-z0-9._-]*", slug)
    assert slug == "hello-world-unit-2"


def test_nested_directives_render_nested_divs() -> None:
    html = render(":::: key Outer\n::: warn Inner\n- Be careful\n:::\n::::\n")
    assert '<div class="callout key">' in html
    assert '<div class="callout warn">' in html
    assert html.index('<div class="callout key">') < html.index('<div class="callout warn">')


def test_unknown_kind_renders_generic_callout() -> None:
    html = render("::: weird_kind\nSome content\n:::\n")
    assert '<div class="callout generic">' in html
    assert "weird_kind" not in html


def test_text_is_escaped_in_directives() -> None:
    html = render("::: key\n5 < 6 & 7 > 3\n:::\n")
    assert "5 &lt; 6 &amp; 7 &gt; 3" in html


def test_invalid_directive_marker_stays_plain_text() -> None:
    html = render("::: some.thing\ncontent\n:::\n")
    assert "callout" not in html
    assert "::: some.thing" in html
