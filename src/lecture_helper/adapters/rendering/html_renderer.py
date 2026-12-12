"""Interactive standalone HTML renderer (Phase 5.1).

Implements :class:`~lecture_helper.domain.interfaces.DocumentRenderer` for
``OutputFormat.html`` using:

* :class:`~lecture_helper.templates.registry.StaticTemplateRegistry` (allowlist
  enforcement against path traversal);
* :func:`~lecture_helper.adapters.rendering.markdown_dialect.build_dialect_markdown`
  (contract directives, tables, math spans, heading anchors);
* :class:`~lecture_helper.adapters.rendering.sanitizer.Nh3HTMLSanitizer`
  (sanitizes LLM-produced body HTML *before* template assembly);
* Jinja2 templates with inlined CSS/JS and zero external CDN dependencies.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from jinja2 import Environment, PackageLoader, TemplateError, select_autoescape

from lecture_helper.adapters.rendering.markdown_dialect import (
    build_dialect_markdown,
    slugify_heading,
)
from lecture_helper.adapters.rendering.sanitizer import Nh3HTMLSanitizer
from lecture_helper.domain.errors import LectureHelperError, RenderingFailedError
from lecture_helper.domain.interfaces import HTMLSanitizer, TemplateRegistry
from lecture_helper.domain.models import OutputFormat
from lecture_helper.templates.registry import StaticTemplateRegistry

if TYPE_CHECKING:
    from markdown_it import MarkdownIt
    from markdown_it.token import Token

#: Built-in theme identifiers matching ``templates/partials/themes/*.css.j2``.
THEMES: Final[tuple[str, ...]] = ("slate", "forest", "cafe", "paper")
DEFAULT_THEME: Final = "slate"

_HEADING_TEXT_TYPES: Final[frozenset[str]] = frozenset({"text", "code_inline"})
_UNIT_RE: Final = re.compile(r"^\*\*Unit:\*\*\s*(.*)$", re.MULTILINE)
_TOPIC_RE: Final = re.compile(r"^\*\*Topic:\*\*\s*(.*)$", re.MULTILINE)


@dataclass(frozen=True)
class TocItem:
    """One section entry rendered in the sidebar table of contents."""

    anchor: str
    title: str


def _build_default_env() -> Environment:
    return Environment(
        loader=PackageLoader("lecture_helper", "templates"),
        autoescape=select_autoescape(enabled_extensions=("html", "j2")),
        trim_blocks=True,
        lstrip_blocks=True,
    )


def _inline_text(children: list[Token] | None) -> str:
    if not children:
        return ""
    return "".join(child.content for child in children if child.type in _HEADING_TEXT_TYPES)


def _extract_document_meta(
    markdown_content: str, tokens: list[Token]
) -> tuple[str, str, str, list[TocItem]]:
    """Pull document title, unit, topic, and h2 TOC entries from the token stream."""
    title = ""
    toc_items: list[TocItem] = []

    for idx, token in enumerate(tokens):
        if token.type != "heading_open":
            continue
        inline = tokens[idx + 1] if idx + 1 < len(tokens) else None
        text = _inline_text(inline.children) if inline and inline.type == "inline" else ""
        if token.tag == "h1" and not title:
            title = text
        elif token.tag == "h2" and text:
            raw_anchor = token.attrGet("id")
            anchor = str(raw_anchor) if raw_anchor else slugify_heading(text)
            toc_items.append(TocItem(anchor=anchor, title=text))

    unit_match = _UNIT_RE.search(markdown_content)
    topic_match = _TOPIC_RE.search(markdown_content)
    unit = unit_match.group(1).strip() if unit_match else ""
    topic = topic_match.group(1).strip() if topic_match else ""
    return title or "Study Notes", unit, topic, toc_items


class JinjaHTMLRenderer:
    """Renders contract Markdown into a self-contained interactive HTML document."""

    def __init__(
        self,
        *,
        registry: TemplateRegistry | None = None,
        sanitizer: HTMLSanitizer | None = None,
        markdown: MarkdownIt | None = None,
        template_env: Environment | None = None,
        default_theme: str = DEFAULT_THEME,
    ) -> None:
        if default_theme not in THEMES:
            msg = f"unknown default theme {default_theme!r}; expected one of {THEMES}"
            raise ValueError(msg)
        self._registry: TemplateRegistry = registry or StaticTemplateRegistry()
        self._sanitizer: HTMLSanitizer = sanitizer or Nh3HTMLSanitizer()
        self._markdown: MarkdownIt = markdown or build_dialect_markdown()
        self._env: Environment = template_env or _build_default_env()
        self._default_theme = default_theme

    def render_html(self, markdown_content: str, template_name: str) -> str:
        """Render contract Markdown to a complete standalone HTML string."""
        resolved = self._registry.resolve(template_name)
        tokens = self._markdown.parse(markdown_content)
        title, unit, topic, toc_items = _extract_document_meta(markdown_content, tokens)

        raw_body = self._markdown.renderer.render(tokens, self._markdown.options, {})
        body_html = self._sanitizer.sanitize(raw_body)
        has_bilingual = 'data-lang-primary="' in body_html and 'data-lang-secondary="' in body_html

        try:
            template = self._env.get_template(resolved)
            return template.render(
                title=title,
                unit=unit,
                topic=topic,
                toc_items=toc_items,
                body_html=body_html,
                has_bilingual=has_bilingual,
                themes=THEMES,
                default_theme=self._default_theme,
            )
        except LectureHelperError:
            raise
        except TemplateError as exc:
            msg = f"failed to render HTML template {resolved!r}"
            raise RenderingFailedError(msg) from exc

    def render(
        self,
        markdown_content: str,
        template_name: str,
        output_format: OutputFormat,
    ) -> bytes:
        """Implement :class:`DocumentRenderer` for ``OutputFormat.html``."""
        if output_format is not OutputFormat.html:
            msg = f"JinjaHTMLRenderer only supports html output, got {output_format.value!r}"
            raise RenderingFailedError(msg, code="unsupported_output_format")
        return self.render_html(markdown_content, template_name).encode("utf-8")
