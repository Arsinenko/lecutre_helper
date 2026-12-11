"""Contract dialect serializer (Phase 2).

``DocumentRenderer.render`` takes *Markdown*, so after the service has parsed and
re-shaped the AST (diagram stripping, empty-section pruning) it re-serialises the
document back into the same directive dialect the Phase 3 parser understands::

    # Title
    **Unit:** ...   **Topic:** ...
    ::: summary ... :::
    ## Section heading
    ::: key ::: | ::: warn ::: | ::: example extra :::
    ::: table "caption" ::: | ::: diagram "caption" :::
    $$ ... $$ | \\( ... \\)

Keeping the serializer in ``services/`` preserves the dependency rule: it is pure
logic over domain models, symmetric with (and independent from) the Phase 3
markdown-it adapter.
"""

from __future__ import annotations

from typing import Final

from lecture_helper.domain.models import (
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

_BLOCK_CLOSE: Final = ":::"


def _fence(kind: str, title: str = "") -> str:
    return f"::: {kind} {title}".rstrip() if title else f"::: {kind}"


def _item_list(items: list[str]) -> list[str]:
    return [f"- {item}" for item in items]


def _formula(formula: FormulaBlock) -> str:
    if formula.display:
        return f"$$\n{formula.latex}\n$$"
    return rf"\({formula.latex}\)"


def _executive_summary(summary: ExecutiveSummary) -> list[str]:
    lines = [_fence("summary")]
    if summary.summary_table:
        lines.append(summary.summary_table.rstrip())
    for latex in summary.core_formulas:
        lines.extend(["", f"$$\n{latex}\n$$"])
    lines.append(_BLOCK_CLOSE)
    return lines


def _block(block: object) -> list[str]:
    match block:
        case ParagraphBlock(text=text):
            return [text.rstrip()]
        case KeyBlock(title=title, items=items):
            return [_fence("key", title), *_item_list(items), _BLOCK_CLOSE]
        case WarnBlock(title=title, items=items):
            return [_fence("warn", title), *_item_list(items), _BLOCK_CLOSE]
        case ExampleBlock(text=text, extra=extra):
            fence = "::: example extra" if extra else "::: example"
            return [fence, text.rstrip(), _BLOCK_CLOSE]
        case FormulaBlock() as formula:
            return [_formula(formula)]
        case TableBlock(markdown=markdown, caption=caption):
            return [_fence("table", f'"{caption}"'), markdown.rstrip(), _BLOCK_CLOSE]
        case DiagramBlock(svg=svg, caption=caption):
            return [_fence("diagram", f'"{caption}"'), svg.rstrip(), _BLOCK_CLOSE]
        case _:  # pragma: no cover - exhaustiveness is enforced by mypy
            msg = f"unsupported block type {type(block).__name__}"
            raise TypeError(msg)


def _section(section: Section) -> list[str]:
    lines = [f"## {section.title}"]
    for block in section.blocks:
        lines.extend(_block(block))
        lines.append("")
    return lines


def document_to_markdown(document: NoteDocument) -> str:
    """Render a :class:`NoteDocument` AST back into contract Markdown."""
    lines = [
        f"# {document.title}",
        "",
        f"**Unit:** {document.unit}",
        f"**Topic:** {document.topic}",
        "",
    ]
    if document.executive_summary is not None:
        lines.extend(_executive_summary(document.executive_summary))
        lines.append("")
    for section in document.sections:
        lines.extend(_section(section))
    return "\n".join(lines).rstrip() + "\n"
