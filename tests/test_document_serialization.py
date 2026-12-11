"""Contract serializer shape tests (pure AST -> contract Markdown)."""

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
from lecture_helper.services.document_serialization import document_to_markdown


def make_document(*, diagram: bool = False) -> NoteDocument:
    blocks: list[BlockUnion] = [
        ParagraphBlock(text="Consumers maximise utility."),
        KeyBlock(title="Core rule", items=["More choice can lower welfare"]),
        WarnBlock(items=["Inference is imperfect"]),
        ExampleBlock(text="Ikea catalog anecdote", extra=True),
        FormulaBlock(latex=r"\sum_i p_i x_i"),
        FormulaBlock(latex=r"E=mc^2", display=False),
        TableBlock(markdown="| a | b |\n| - | - |\n| 1 | 2 |", caption="Trade-offs"),
    ]
    if diagram:
        blocks.append(DiagramBlock(svg="<svg viewBox='0 0 10 10'></svg>", caption="Supply curve"))
    return NoteDocument(
        title="Microeconomics",
        unit="Lecture 4",
        topic="Consumer choice",
        executive_summary=ExecutiveSummary(
            summary_table="| term | meaning |\n| - | - |\n| welfare | aggregate utility |",
            core_formulas=[r"\sum_i p_i x_i"],
        ),
        sections=[Section(anchor="consumer-choice", title="Consumer Choice", blocks=blocks)],
    )


def test_metadata_header_and_section_heading() -> None:
    markdown = document_to_markdown(make_document())
    assert markdown.startswith("# Microeconomics\n")
    assert "**Unit:** Lecture 4" in markdown
    assert "**Topic:** Consumer choice" in markdown
    assert "## Consumer Choice" in markdown


def test_every_block_kind_uses_its_directive() -> None:
    markdown = document_to_markdown(make_document())
    markers = [
        "::: summary",
        "::: key Core rule",
        "::: warn",
        "::: example extra",
        "$$\n\\sum_i p_i x_i\n$$",
        r"\(E=mc^2\)",
        '::: table "Trade-offs"',
    ]
    for marker in markers:
        assert marker in markdown, marker
    # Five fenced blocks (summary, key, warn, example, table) x open/close fence.
    assert markdown.count(":::") == 10


def test_diagrams_only_present_when_in_ast() -> None:
    assert "<svg" in document_to_markdown(make_document(diagram=True))
    assert '::: diagram "Supply curve"' in document_to_markdown(make_document(diagram=True))
    assert "<svg" not in document_to_markdown(make_document(diagram=False))
