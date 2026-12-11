"""Contract parser tests (contract Markdown -> ``NoteDocument`` AST)."""

import pytest

from lecture_helper.adapters.rendering.note_parser import MarkdownNoteParser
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
from lecture_helper.services.document_serialization import document_to_markdown

BASE = "# T\n\n**Unit:** U\n**Topic:** T\n\n## S\n\nContent.\n"


def make_document(*, diagram: bool = False) -> NoteDocument:
    """Golden fixture mirroring ``tests/test_document_serialization.py``."""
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


def test_parses_title_metadata_and_section() -> None:
    document = MarkdownNoteParser().parse(BASE)
    assert document.title == "T"
    assert document.unit == "U"
    assert document.topic == "T"
    assert document.executive_summary is None
    assert len(document.sections) == 1
    section = document.sections[0]
    assert section.title == "S"
    assert section.anchor == "s"
    assert section.blocks == [ParagraphBlock(text="Content.")]


def test_key_directive_to_key_block() -> None:
    markdown = BASE + "\n::: key Core rule\n- First rule\n- Second rule\n:::\n"
    document = MarkdownNoteParser().parse(markdown)
    blocks = document.sections[0].blocks
    assert blocks[1] == KeyBlock(title="Core rule", items=["First rule", "Second rule"])


def test_warn_example_and_bare_extra_directives() -> None:
    markdown = (
        "# T\n\n**Unit:** U\n**Topic:** T\n\n## S\n\n"
        "::: warn\n- Be careful\n:::\n\n"
        "::: example extra\nAn analogy\n:::\n\n"
        "::: extra\nStripped in essentials mode\n:::\n"
    )
    document = MarkdownNoteParser().parse(markdown)
    assert document.sections[0].blocks == [
        WarnBlock(items=["Be careful"]),
        ExampleBlock(text="An analogy", extra=True),
        ExampleBlock(text="Stripped in essentials mode", extra=True),
    ]


def test_table_and_diagram_keep_payload_and_caption() -> None:
    svg = "<svg viewBox='0 0 10 10'></svg>"
    markdown = (
        "# T\n\n**Unit:** U\n**Topic:** T\n\n## S\n\n"
        '::: table "Trade-offs"\n| a | b |\n| - | - |\n| 1 | 2 |\n:::\n\n'
        f'::: diagram "Supply curve"\n{svg}\n:::\n'
    )
    document = MarkdownNoteParser().parse(markdown)
    assert document.sections[0].blocks == [
        TableBlock(markdown="| a | b |\n| - | - |\n| 1 | 2 |", caption="Trade-offs"),
        DiagramBlock(svg=svg, caption="Supply curve"),
    ]


def test_summary_splits_leading_table_and_dollar_formulas() -> None:
    markdown = (
        "# T\n\n**Unit:** U\n**Topic:** T\n\n"
        "::: summary\n"
        "| term | meaning |\n| - | - |\n| welfare | utility |\n\n"
        "$$\n\\sum_i p_i x_i\n$$\n\n"
        "$$\nE=mc^2\n$$\n"
        ":::\n\n"
        "## S\n\nText.\n"
    )
    document = MarkdownNoteParser().parse(markdown)
    assert document.executive_summary == ExecutiveSummary(
        summary_table="| term | meaning |\n| - | - |\n| welfare | utility |",
        core_formulas=[r"\sum_i p_i x_i", "E=mc^2"],
    )
    assert document.sections[0].blocks == [ParagraphBlock(text="Text.")]


def test_inline_formula_paragraph_becomes_formula_block() -> None:
    markdown = BASE.replace("Content.", r"\(E=mc^2\)")
    document = MarkdownNoteParser().parse(markdown)
    assert document.sections[0].blocks == [FormulaBlock(latex="E=mc^2", display=False)]


def test_display_formula_block_token() -> None:
    markdown = BASE.replace("Content.", "$$\nE=mc^2\n$$")
    document = MarkdownNoteParser().parse(markdown)
    assert document.sections[0].blocks == [FormulaBlock(latex="E=mc^2", display=True)]


def test_unknown_directive_kind_degrades_to_paragraph() -> None:
    markdown = BASE + "\n::: weird_kind\nSome content\n:::\n"
    document = MarkdownNoteParser().parse(markdown)
    assert document.sections[0].blocks[1] == ParagraphBlock(text="Some content")


def test_nested_directive_degrades_to_paragraph() -> None:
    markdown = (
        "# T\n\n**Unit:** U\n**Topic:** T\n\n## S\n\n"
        ":::: key Outer\n::: warn Inner\n- Be careful\n:::\n::::\n"
    )
    document = MarkdownNoteParser().parse(markdown)
    blocks = document.sections[0].blocks
    assert len(blocks) == 1
    assert isinstance(blocks[0], ParagraphBlock)
    # Raw directive text is preserved as safe prose, never leaked into markup.
    assert "warn" in blocks[0].text


def test_key_directive_with_prose_degrades_to_paragraph() -> None:
    markdown = BASE + "\n::: key\nUnexpected prose here\n:::\n"
    document = MarkdownNoteParser().parse(markdown)
    assert document.sections[0].blocks[1] == ParagraphBlock(text="Unexpected prose here")


def test_deep_heading_degrades_to_paragraph() -> None:
    markdown = BASE.replace("## S", "## S\n\n### Sub")
    document = MarkdownNoteParser().parse(markdown)
    assert document.sections[0].blocks == [
        ParagraphBlock(text="Sub"),
        ParagraphBlock(text="Content."),
    ]


def test_multiple_sections_keep_order_and_anchors() -> None:
    markdown = "# T\n\n**Unit:** U\n**Topic:** T\n\n## A\n\nFirst.\n\n## B\n\nSecond.\n"
    document = MarkdownNoteParser().parse(markdown)
    assert [section.title for section in document.sections] == ["A", "B"]
    assert [section.anchor for section in document.sections] == ["a", "b"]
    assert document.sections[0].blocks == [ParagraphBlock(text="First.")]
    assert document.sections[1].blocks == [ParagraphBlock(text="Second.")]


def test_crlf_input_is_normalized_like_markdown_it() -> None:
    markdown = "# T\r\n\r\n**Unit:** U\r\n**Topic:** T\r\n\r\n## S\r\n\r\nText.\r\n"
    document = MarkdownNoteParser().parse(markdown)
    assert document.title == "T"
    assert document.sections[0].blocks == [ParagraphBlock(text="Text.")]


def test_missing_title_raises_missing_metadata() -> None:
    with pytest.raises(GenerationFailedError) as exc_info:
        MarkdownNoteParser().parse("**Unit:** U\n**Topic:** T\n\n## S\n\nText.\n")
    assert exc_info.value.code == "missing_metadata"


def test_missing_unit_and_topic_raise_missing_metadata() -> None:
    with pytest.raises(GenerationFailedError) as exc_info:
        MarkdownNoteParser().parse("# T\n\n## S\n\nText.\n")
    assert exc_info.value.code == "missing_metadata"


def test_empty_metadata_values_are_left_to_service_validation() -> None:
    markdown = "# T\n\n**Unit:**\n**Topic:**\n\n## S\n\nText.\n"
    document = MarkdownNoteParser().parse(markdown)
    assert document.unit == ""
    assert document.topic == ""


def test_round_trip_serialized_document_is_stable() -> None:
    document = make_document()
    parsed = MarkdownNoteParser().parse(document_to_markdown(document))
    assert parsed == document


def test_round_trip_with_diagram_is_stable() -> None:
    document = make_document(diagram=True)
    parsed = MarkdownNoteParser().parse(document_to_markdown(document))
    assert parsed == document
