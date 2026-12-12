"""Contract note parser (Phase 3): markdown-it token stream -> ``NoteDocument``.

Implements the :class:`~lecture_helper.domain.interfaces.NoteParser` protocol over
the exact dialect produced by
:func:`~lecture_helper.services.document_serialization.document_to_markdown`, so
``parse(document_to_markdown(doc)) == doc`` for well-formed documents.

Structure comes from the shared markdown-it token stream
(:mod:`lecture_helper.adapters.rendering.markdown_dialect`); payloads that must
survive byte-exact (table markdown, raw SVG, LaTeX, prose) are recovered from the
original source lines via each token's ``map`` range. Anything that does not fit
the contract (unknown directive kinds, nested containers inside list callouts)
degrades to a safe generic :class:`ParagraphBlock`.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final

from lecture_helper.adapters.rendering.markdown_dialect import (
    CONTAINER_NAME,
    KNOWN_KINDS,
    build_dialect_markdown,
    extract_caption,
    parse_directive_params,
    slugify_heading,
)
from lecture_helper.domain.errors import GenerationFailedError
from lecture_helper.domain.models import (
    BlockUnion,
    DiagramBlock,
    ExampleBlock,
    ExecutiveSummary,
    FormulaBlock,
    KeyBlock,
    NoteDocument,
    ParagraphBlock,
    Section,
    TableBlock,
    WarnBlock,
)

if TYPE_CHECKING:
    from markdown_it import MarkdownIt
    from markdown_it.token import Token

#: Module-level dialect instance; markdown-it parses are stateless between calls.
_MARKDOWN: Final[MarkdownIt] = build_dialect_markdown()

#: Same normalization markdown-it applies in its ``normalize`` core rule, so
#: ``map`` line indices line up with our split of the source.
_NEWLINES_RE: Final = re.compile(r"\r\n?|\n")

_CONTAINER_OPEN: Final = f"container_{CONTAINER_NAME}_open"
_CONTAINER_CLOSE: Final = f"container_{CONTAINER_NAME}_close"

_UNIT_RE: Final = re.compile(r"^\*\*Unit:\*\*\s*(.*)$")
_TOPIC_RE: Final = re.compile(r"^\*\*Topic:\*\*\s*(.*)$")
_BULLET_RE: Final = re.compile(r"^[-*+]\s+(.*)$")
_FORMULA_FENCE_RE: Final = re.compile(r"^\s*\$\$\s*$")

#: Heading text is built from these inline token types (same rule the anchors
#: plugin uses for slugs).
_HEADING_TEXT_TYPES: Final[frozenset[str]] = frozenset({"text", "code_inline"})


def _inline_text(children: list[Token] | None) -> str:
    if not children:
        return ""
    return "".join(child.content for child in children if child.type in _HEADING_TEXT_TYPES)


def _raw_lines(lines: list[str], token: Token) -> list[str]:
    """Source lines covered by ``token.map`` (empty list when unmapped)."""
    if token.map is None:
        return []
    start, end = token.map
    return lines[start:end]


def _find_matching_close(tokens: list[Token], open_idx: int) -> int | None:
    """Index of the container close token matching the open token at ``open_idx``."""
    depth = 0
    for idx in range(open_idx, len(tokens)):
        token = tokens[idx]
        if token.type == _CONTAINER_OPEN:
            depth += 1
        elif token.type == _CONTAINER_CLOSE:
            depth -= 1
            if depth == 0:
                return idx
    return None


def _has_nested_container(tokens: list[Token], start: int, end: int) -> bool:
    return any(tokens[idx].type == _CONTAINER_OPEN for idx in range(start, end))


def _parse_summary(content: list[str]) -> ExecutiveSummary:
    """Split ``::: summary`` content into a leading table and ``$$`` formulas."""
    table_lines: list[str] = []
    formulas: list[str] = []
    idx = 0
    total = len(content)
    while idx < total:
        stripped = content[idx].strip()
        if not stripped or stripped.startswith("$$"):
            break
        table_lines.append(content[idx])
        idx += 1
    while idx < total:
        stripped = content[idx].strip()
        if _FORMULA_FENCE_RE.match(stripped):
            idx += 1
            group: list[str] = []
            while idx < total and not _FORMULA_FENCE_RE.match(content[idx].strip()):
                group.append(content[idx])
                idx += 1
            latex = "\n".join(group).strip()
            if latex:
                formulas.append(latex)
            idx += 1  # skip the closing fence
        elif stripped.startswith("$$") and stripped.endswith("$$"):
            latex = stripped[2:-2].strip()
            if latex:
                formulas.append(latex)
            idx += 1
        else:
            idx += 1
    return ExecutiveSummary(summary_table="\n".join(table_lines).rstrip(), core_formulas=formulas)


def _parse_callout_list(
    kind: str, title: str, content: list[str]
) -> KeyBlock | WarnBlock | ParagraphBlock:
    """Parse ``::: key`` / ``::: warn`` content; degrade mixed prose to a paragraph."""
    items: list[str] = []
    for line in content:
        if not line.strip():
            continue
        match = _BULLET_RE.match(line)
        if match is None:
            return ParagraphBlock(text="\n".join(content))
        items.append(match.group(1))
    if kind == "key":
        return KeyBlock(title=title, items=items)
    return WarnBlock(title=title, items=items)


class MarkdownNoteParser:
    """Parses contract Markdown into the :class:`NoteDocument` AST."""

    def parse(self, markdown: str) -> NoteDocument:
        source = _NEWLINES_RE.sub("\n", markdown)
        lines = source.split("\n")
        tokens = _MARKDOWN.parse(source)

        title = ""
        unit: str | None = None
        topic: str | None = None
        summary: ExecutiveSummary | None = None
        sections: list[Section] = []
        current: Section | None = None

        idx = 0
        total = len(tokens)
        while idx < total:
            token = tokens[idx]
            if token.type == "heading_open":
                if token.tag == "h1" and not title:
                    title = self._heading_text(tokens, idx)
                elif token.tag == "h2":
                    section_title = self._heading_text(tokens, idx)
                    current = Section(anchor=slugify_heading(section_title), title=section_title)
                    sections.append(current)
                elif token.tag in {"h3", "h4", "h5", "h6"}:
                    # Contract knows only h1/h2; deeper headings degrade to prose.
                    text = self._heading_text(tokens, idx)
                    if current is not None and text:
                        current.blocks.append(ParagraphBlock(text=text))
                idx += 1
                continue
            if token.type == "paragraph_open":
                raw = _raw_lines(lines, token)
                if current is None:
                    meta_unit, meta_topic = _scan_metadata(raw)
                    if meta_unit is not None or meta_topic is not None:
                        if meta_unit is not None:
                            unit = meta_unit
                        if meta_topic is not None:
                            topic = meta_topic
                        idx += 1
                        continue
                block = self._paragraph_block(tokens, idx, lines)
                if current is not None and block is not None:
                    current.blocks.append(block)
                idx += 1
                continue
            if token.type == "formula_block":
                if current is not None:
                    current.blocks.append(FormulaBlock(latex=token.content, display=True))
                idx += 1
                continue
            if token.type == "html_block":
                if current is not None:
                    raw_html = token.content.rstrip()
                    if raw_html:
                        current.blocks.append(ParagraphBlock(text=raw_html))
                idx += 1
                continue
            if token.type == _CONTAINER_OPEN:
                close_idx = _find_matching_close(tokens, idx)
                if close_idx is None:  # pragma: no cover - a close token always exists
                    idx += 1
                    continue
                kind, args = parse_directive_params(token.info)
                content = _raw_lines(lines, token)[1:]
                nested = _has_nested_container(tokens, idx + 1, close_idx)
                if kind == "summary" and not nested and summary is None:
                    summary = _parse_summary(content)
                elif current is not None and kind in KNOWN_KINDS and not nested:
                    current.blocks.append(self._container_block(kind, args, content))
                elif current is not None:
                    # Unknown kind or nested directives: safe generic block.
                    current.blocks.append(ParagraphBlock(text="\n".join(content)))
                idx = close_idx + 1
                continue
            idx += 1

        if not title:
            msg = "generated notes are missing the title heading"
            raise GenerationFailedError(msg, code="missing_metadata")
        if unit is None:
            msg = "generated notes are missing the **Unit:** metadata line"
            raise GenerationFailedError(msg, code="missing_metadata")
        if topic is None:
            msg = "generated notes are missing the **Topic:** metadata line"
            raise GenerationFailedError(msg, code="missing_metadata")
        return NoteDocument(
            title=title,
            unit=unit,
            topic=topic,
            executive_summary=summary,
            sections=sections,
        )

    def _heading_text(self, tokens: list[Token], idx: int) -> str:
        """Text of the inline token that follows a heading open token."""
        if idx + 1 < len(tokens) and tokens[idx + 1].type == "inline":
            return _inline_text(tokens[idx + 1].children)
        return ""

    def _paragraph_block(
        self, tokens: list[Token], idx: int, lines: list[str]
    ) -> BlockUnion | None:
        """Classify a paragraph as a formula or prose block; ``None`` when empty."""
        inline = tokens[idx + 1] if idx + 1 < len(tokens) else None
        if (
            inline is not None
            and inline.children is not None
            and len(inline.children) == 1
            and inline.children[0].type == "formula_inline"
        ):
            latex = inline.children[0].content.strip()
            if latex:
                return FormulaBlock(latex=latex, display=False)
        text = "\n".join(_raw_lines(lines, tokens[idx])).rstrip()
        if not text:
            return None
        return ParagraphBlock(text=text)

    def _container_block(self, kind: str, args: str, content: list[str]) -> BlockUnion:
        """Build the block for a known, flat directive container."""
        match kind:
            case "key" | "warn":
                return _parse_callout_list(kind, args, content)
            case "example" | "extra":
                extra = kind == "extra" or "extra" in args.split()
                return ExampleBlock(text="\n".join(content).rstrip(), extra=extra)
            case "table":
                return TableBlock(
                    markdown="\n".join(content).rstrip(),
                    caption=extract_caption(args),
                )
            case "diagram":
                return DiagramBlock(
                    svg="\n".join(content).rstrip(),
                    caption=extract_caption(args),
                )
        return ParagraphBlock(text="\n".join(content))


def _scan_metadata(raw: list[str]) -> tuple[str | None, str | None]:
    """Extract ``**Unit:**`` / ``**Topic:**`` values from header paragraph lines."""
    unit: str | None = None
    topic: str | None = None
    for line in raw:
        unit_match = _UNIT_RE.match(line)
        if unit_match is not None:
            unit = unit_match.group(1)
        topic_match = _TOPIC_RE.match(line)
        if topic_match is not None:
            topic = topic_match.group(1)
    return unit, topic
