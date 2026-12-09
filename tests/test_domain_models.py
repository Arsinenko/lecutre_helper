"""Domain model validation, coercion and round-trip tests."""

import pytest
from pydantic import ValidationError

from lecture_helper.domain.models import (
    BLOCK_ADAPTER,
    LECTURE_SOURCE_ADAPTER,
    AudioSource,
    BilingualSettings,
    DiagramBlock,
    ExampleBlock,
    FormulaBlock,
    GenerationOptions,
    KeyBlock,
    LectureSource,
    NoteDocument,
    OutputFormat,
    ParagraphBlock,
    RenderedDocument,
    Section,
    TableBlock,
    TextSource,
    WarnBlock,
)


def test_output_format_coerces_strings() -> None:
    assert OutputFormat("html") is OutputFormat.html
    assert OutputFormat("pdf") is OutputFormat.pdf
    assert OutputFormat.html.value == "html"
    with pytest.raises(ValueError):
        OutputFormat("python-docx")


def test_generation_options_defaults() -> None:
    options = GenerationOptions()
    assert options.language == "en"
    assert options.diagrams_enabled is False
    assert options.essentials_ratio == 0.5
    assert options.template_name == "default"
    assert options.bilingual is None


def test_generation_options_rejects_bad_language() -> None:
    with pytest.raises(ValidationError):
        GenerationOptions(language="Russian!")


def test_generation_options_rejects_ratio_out_of_range() -> None:
    with pytest.raises(ValidationError):
        GenerationOptions(essentials_ratio=1.5)


def test_bilingual_settings_requires_distinct_languages() -> None:
    with pytest.raises(ValidationError):
        BilingualSettings(primary_language="en", secondary_language="en")
    settings = BilingualSettings(primary_language="en", secondary_language="ru")
    assert settings.mode == "toggled"


def test_generation_options_nested_bilingual_coercion() -> None:
    options = GenerationOptions.model_validate(
        {
            "language": "de",
            "bilingual": {"primary_language": "de", "secondary_language": "en"},
            "diagrams_enabled": True,
            "essentials_ratio": 0.2,
        }
    )
    assert options.diagrams_enabled is True
    assert options.essentials_ratio == 0.2
    assert options.bilingual is not None
    assert options.bilingual.secondary_language == "en"


def test_note_document_round_trip_preserves_all_block_kinds() -> None:
    document = NoteDocument(
        title="Microeconomics I",
        unit="Lecture 4",
        topic="Consumer choice",
        sections=[
            Section(
                anchor="consumer-choice",
                title="Consumer Choice",
                blocks=[
                    ParagraphBlock(text="Consumers maximise utility."),
                    KeyBlock(items=["More choice can lower welfare"]),
                    WarnBlock(title="Edge case", items=["Inference is imperfect"]),
                    ExampleBlock(text="Ikea catalog anecdote", extra=True),
                    FormulaBlock(latex=r"\sum_i p_i x_i"),
                    TableBlock(markdown="| a | b |\n| - | - |\n| 1 | 2 |"),
                    DiagramBlock(svg="<svg></svg>", caption="Supply curve"),
                ],
            )
        ],
    )
    parsed = NoteDocument.model_validate_json(document.model_dump_json())
    assert parsed == document
    kinds = [block.kind for block in parsed.sections[0].blocks]
    assert kinds == ["paragraph", "key", "warn", "example", "formula", "table", "diagram"]


def test_block_adapter_rejects_unknown_kind() -> None:
    with pytest.raises(ValidationError):
        BLOCK_ADAPTER.validate_python({"kind": "mystery", "text": "hi"})


def test_lecture_source_discriminated_union() -> None:
    text = LECTURE_SOURCE_ADAPTER.validate_python({"kind": "text", "text": "hello"})
    assert isinstance(text, TextSource)

    audio = LECTURE_SOURCE_ADAPTER.validate_python(
        {"kind": "audio", "audio_ref": "uploads/42.mp3", "filename": "lecture.mp3"}
    )
    assert isinstance(audio, AudioSource)
    assert audio.audio_ref == "uploads/42.mp3"

    with pytest.raises(ValidationError):
        LECTURE_SOURCE_ADAPTER.validate_python({"kind": "video", "audio_ref": "x"})
    with pytest.raises(ValidationError):
        LECTURE_SOURCE_ADAPTER.validate_python({"kind": "text", "text": ""})
    assert LectureSource is not None


def test_rendered_document_round_trip() -> None:
    rendered = RenderedDocument(
        media_type="text/html",
        filename="lecture-4.html",
        payload=b"<html>ok</html>",
    )
    assert RenderedDocument.model_validate_json(rendered.model_dump_json()) == rendered
