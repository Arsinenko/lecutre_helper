"""``LectureProcessingService`` orchestration against fake abstractions only."""

from dataclasses import dataclass
from io import BytesIO
from typing import BinaryIO

import pytest

from lecture_helper.domain.errors import (
    AudioValidationError,
    EmptyTranscriptError,
    GenerationFailedError,
    RenderingFailedError,
    TemplateNotAllowedError,
    TranscriptionFailedError,
)
from lecture_helper.domain.models import (
    AudioSource,
    BilingualSettings,
    BlockUnion,
    DiagramBlock,
    GenerationOptions,
    KeyBlock,
    NoteDocument,
    OutputFormat,
    ParagraphBlock,
    Section,
    TextSource,
)
from lecture_helper.services.audio_validator import AudioValidator
from lecture_helper.services.lecture_processing import LectureProcessingService

MIN_CHARS = 40
LONG_TRANSCRIPT = "consumers maximise utility subject to budget constraints " * 3
AUDIO_BYTES = b"fake-mpeg-bytes"
AUDIO_SIZE = len(AUDIO_BYTES)


def make_blocks(*, diagram: bool = False) -> list[BlockUnion]:
    blocks: list[BlockUnion] = [
        ParagraphBlock(text="Supply rises with demand."),
        KeyBlock(items=["Marginal cost rises"]),
    ]
    if diagram:
        blocks.append(DiagramBlock(svg="<svg onload='x'></svg>", caption="Supply curve"))
    return blocks


def make_document(
    *,
    diagram: bool = False,
    title: str = "Microeconomics",
    unit: str = "Lecture 4",
    blocks: list[BlockUnion] | None = None,
) -> NoteDocument:
    return NoteDocument(
        title=title,
        unit=unit,
        topic="Consumer choice",
        sections=[
            Section(
                anchor="consumer-choice",
                title="Consumer Choice",
                blocks=blocks or make_blocks(diagram=diagram),
            )
        ],
    )


class FakeTranscriber:
    def __init__(self, transcript: str = LONG_TRANSCRIPT, *, fail: bool = False) -> None:
        self.transcript = transcript
        self.fail = fail
        self.filenames: list[str] = []
        self.calls = 0

    async def transcribe(self, audio_source: BinaryIO, *, filename: str) -> str:
        self.calls += 1
        self.filenames.append(filename)
        if self.fail:
            msg = "upstream whisper outage"
            raise RuntimeError(msg)
        return self.transcript


class FakeGenerator:
    def __init__(self, markdown: str = "# contract", *, fail: bool = False) -> None:
        self.markdown = markdown
        self.fail = fail
        self.calls = 0
        self.options_seen: list[GenerationOptions] = []

    async def generate_markdown(self, transcript: str, options: GenerationOptions) -> str:
        self.calls += 1
        self.options_seen.append(options)
        if self.fail:
            msg = "prompt contract violated"
            raise GenerationFailedError(msg)
        return self.markdown


class FakeParser:
    def __init__(self, document: NoteDocument, *, fail: bool = False) -> None:
        self.document = document
        self.fail = fail
        self.calls = 0

    def parse(self, markdown: str) -> NoteDocument:
        self.calls += 1
        if self.fail:
            msg = "malformed notes"
            raise ValueError(msg)
        return self.document


class FakeRenderer:
    def __init__(self, payload: bytes = b"<html>notes</html>", *, fail: bool = False) -> None:
        self.payload = payload
        self.fail = fail
        self.calls = 0
        self.seen: list[tuple[str, str, OutputFormat]] = []

    def render(
        self, markdown_content: str, template_name: str, output_format: OutputFormat
    ) -> bytes:
        self.calls += 1
        self.seen.append((markdown_content, template_name, output_format))
        if self.fail:
            msg = "template exploded"
            raise RuntimeError(msg)
        return self.payload + markdown_content.encode()


class FakeSanitizer:
    def __init__(self) -> None:
        self.calls = 0

    def sanitize(self, html: str) -> str:
        self.calls += 1
        return html.replace("<svg onload='x'>", "<svg>")


class FakeRegistry:
    def __init__(self, *, deny: bool = False) -> None:
        self.deny = deny
        self.resolved: list[str] = []

    def resolve(self, template_name: str) -> str:
        self.resolved.append(template_name)
        if self.deny:
            msg = "template not allowed"
            raise TemplateNotAllowedError(msg)
        return f"templates/{template_name}.html.j2"


@dataclass
class Harness:
    """Bundled fakes so each test asserts on both the result and the call log."""

    service: LectureProcessingService
    transcriber: FakeTranscriber
    generator: FakeGenerator
    parser: FakeParser
    renderer: FakeRenderer
    sanitizer: FakeSanitizer
    registry: FakeRegistry


def build_harness(
    *,
    document: NoteDocument | None = None,
    transcript: str = LONG_TRANSCRIPT,
    transcribe_fail: bool = False,
    markdown: str = "# contract",
    generate_fail: bool = False,
    parse_fail: bool = False,
    payload: bytes = b"<html>notes</html>",
    render_fail: bool = False,
    deny_template: bool = False,
    max_bytes: int = 1024,
    min_transcript_chars: int = MIN_CHARS,
) -> Harness:
    transcriber = FakeTranscriber(transcript, fail=transcribe_fail)
    generator = FakeGenerator(markdown, fail=generate_fail)
    parser = FakeParser(document or make_document(), fail=parse_fail)
    renderer = FakeRenderer(payload, fail=render_fail)
    sanitizer = FakeSanitizer()
    registry = FakeRegistry(deny=deny_template)
    service = LectureProcessingService(
        transcriber=transcriber,
        generator=generator,
        parser=parser,
        renderer=renderer,
        validator=AudioValidator(max_bytes=max_bytes),
        sanitizer=sanitizer,
        templates=registry,
        min_transcript_chars=min_transcript_chars,
    )
    return Harness(
        service=service,
        transcriber=transcriber,
        generator=generator,
        parser=parser,
        renderer=renderer,
        sanitizer=sanitizer,
        registry=registry,
    )


TEXT_SOURCE = TextSource(kind="text", text=LONG_TRANSCRIPT)
AUDIO_SOURCE = AudioSource(kind="audio", audio_ref="uploads/42.mp3", filename="lecture.mp3")


def audio_stream() -> BinaryIO:
    return BytesIO(AUDIO_BYTES)


async def test_text_to_html_happy_path() -> None:
    harness = build_harness()
    rendered = await harness.service.process(TEXT_SOURCE, GenerationOptions())

    assert rendered.media_type == "text/html"
    assert rendered.filename == "microeconomics-lecture-4.html"
    assert harness.transcriber.calls == 0
    assert harness.generator.calls == 1
    assert harness.parser.calls == 1
    assert harness.renderer.calls == 1
    assert harness.sanitizer.calls == 1
    assert harness.registry.resolved == ["default"]
    assert b"Supply rises with demand." in rendered.payload


async def test_audio_to_pdf_skips_sanitizer() -> None:
    harness = build_harness()
    rendered = await harness.service.process(
        AUDIO_SOURCE,
        GenerationOptions(template_name="print", diagrams_enabled=True),
        OutputFormat.pdf,
        audio=audio_stream(),
        declared_mime="audio/mpeg",
        size_bytes=AUDIO_SIZE,
    )

    assert rendered.media_type == "application/pdf"
    assert rendered.filename.endswith(".pdf")
    assert harness.transcriber.calls == 1
    assert harness.transcriber.filenames == ["lecture.mp3"]
    assert harness.sanitizer.calls == 0
    assert harness.renderer.seen[0][1] == "templates/print.html.j2"
    assert harness.renderer.seen[0][2] is OutputFormat.pdf


async def test_diagram_blocks_stripped_when_disabled() -> None:
    harness = build_harness(document=make_document(diagram=True))
    await harness.service.process(TEXT_SOURCE, GenerationOptions())

    markdown = harness.renderer.seen[0][0]
    assert "<svg" not in markdown
    assert "## Consumer Choice" in markdown
    assert "::: key" in markdown


async def test_diagram_blocks_kept_when_enabled() -> None:
    harness = build_harness(document=make_document(diagram=True))
    await harness.service.process(TEXT_SOURCE, GenerationOptions(diagrams_enabled=True))

    assert "<svg" in harness.renderer.seen[0][0]
    assert "::: diagram" in harness.renderer.seen[0][0]


async def test_section_emptied_by_rules_is_pruned() -> None:
    document = NoteDocument(
        title="Physics",
        unit="Lecture 1",
        topic="Optics",
        sections=[
            Section(anchor="only", title="Only diagrams", blocks=make_blocks(diagram=True)[2:]),
            Section(anchor="prose", title="Prose", blocks=make_blocks()),
        ],
    )
    harness = build_harness(document=document)
    await harness.service.process(TEXT_SOURCE, GenerationOptions())

    markdown = harness.renderer.seen[0][0]
    assert "Only diagrams" not in markdown
    assert "## Prose" in markdown


async def test_document_emptied_by_rules_errors() -> None:
    document = NoteDocument(
        title="Physics",
        unit="Lecture 1",
        topic="Optics",
        sections=[
            Section(anchor="only", title="Only diagrams", blocks=make_blocks(diagram=True)[2:])
        ],
    )
    harness = build_harness(document=document)

    with pytest.raises(GenerationFailedError) as excinfo:
        await harness.service.process(TEXT_SOURCE, GenerationOptions())

    assert excinfo.value.code == "empty_document"
    assert harness.renderer.calls == 0


async def test_unsupported_mime_rejected_before_transcribing() -> None:
    harness = build_harness()

    with pytest.raises(AudioValidationError) as excinfo:
        await harness.service.process(
            AUDIO_SOURCE,
            GenerationOptions(),
            audio=audio_stream(),
            declared_mime="application/pdf",
            size_bytes=AUDIO_SIZE,
        )

    assert excinfo.value.code == "audio_unsupported_mime"
    assert harness.transcriber.calls == 0
    assert harness.sanitizer.calls == 0


async def test_oversize_audio_rejected() -> None:
    harness = build_harness()

    with pytest.raises(AudioValidationError) as excinfo:
        await harness.service.process(
            AUDIO_SOURCE,
            GenerationOptions(),
            audio=audio_stream(),
            declared_mime="audio/mpeg",
            size_bytes=1025,
        )

    assert excinfo.value.code == "audio_too_large"
    assert harness.transcriber.calls == 0


async def test_audio_source_without_stream_rejected() -> None:
    harness = build_harness()

    with pytest.raises(AudioValidationError) as excinfo:
        await harness.service.process(AUDIO_SOURCE, GenerationOptions())

    assert excinfo.value.code == "audio_stream_missing"
    assert harness.transcriber.calls == 0


async def test_mime_extension_mismatch_rejected() -> None:
    harness = build_harness()

    with pytest.raises(AudioValidationError) as excinfo:
        await harness.service.process(
            AUDIO_SOURCE,
            GenerationOptions(),
            audio=audio_stream(),
            declared_mime="audio/webm",
            size_bytes=AUDIO_SIZE,
        )

    assert excinfo.value.code == "audio_mime_mismatch"


async def test_filename_derived_from_audio_ref() -> None:
    harness = build_harness()
    await harness.service.process(
        AudioSource(kind="audio", audio_ref="uploads/97.webm"),
        GenerationOptions(),
        audio=audio_stream(),
        size_bytes=AUDIO_SIZE,
    )

    assert harness.transcriber.filenames == ["97.webm"]


async def test_short_transcript_rejects_generation() -> None:
    harness = build_harness(transcript="too short")

    with pytest.raises(EmptyTranscriptError):
        await harness.service.process(
            AUDIO_SOURCE,
            GenerationOptions(),
            audio=audio_stream(),
            size_bytes=AUDIO_SIZE,
        )

    assert harness.generator.calls == 0


async def test_short_text_source_rejects_generation() -> None:
    harness = build_harness()

    with pytest.raises(EmptyTranscriptError):
        await harness.service.process(TextSource(kind="text", text="  tiny  "), GenerationOptions())

    assert harness.generator.calls == 0


async def test_transcriber_crash_maps_to_transcription_error() -> None:
    harness = build_harness(transcribe_fail=True)

    with pytest.raises(TranscriptionFailedError):
        await harness.service.process(
            AUDIO_SOURCE,
            GenerationOptions(),
            audio=audio_stream(),
            size_bytes=AUDIO_SIZE,
        )


async def test_generator_error_maps_and_parser_is_skipped() -> None:
    harness = build_harness(generate_fail=True)

    with pytest.raises(GenerationFailedError):
        await harness.service.process(TEXT_SOURCE, GenerationOptions())

    assert harness.parser.calls == 0


async def test_blank_markdown_rejected() -> None:
    harness = build_harness(markdown="   ")

    with pytest.raises(GenerationFailedError) as excinfo:
        await harness.service.process(TEXT_SOURCE, GenerationOptions())

    assert excinfo.value.code == "generation_failed"


async def test_parser_crash_maps_to_generation_error() -> None:
    harness = build_harness(parse_fail=True)

    with pytest.raises(GenerationFailedError):
        await harness.service.process(TEXT_SOURCE, GenerationOptions())

    assert harness.renderer.calls == 0


async def test_missing_sections_rejected() -> None:
    harness = build_harness(document=NoteDocument(title="T", unit="U", topic="P"))

    with pytest.raises(GenerationFailedError) as excinfo:
        await harness.service.process(TEXT_SOURCE, GenerationOptions())

    assert excinfo.value.code == "empty_document"


async def test_missing_metadata_rejected() -> None:
    harness = build_harness(document=make_document(title="   "))

    with pytest.raises(GenerationFailedError) as excinfo:
        await harness.service.process(TEXT_SOURCE, GenerationOptions())

    assert excinfo.value.code == "missing_metadata"


async def test_bilingual_pairing_mismatch_rejected() -> None:
    options = GenerationOptions(
        bilingual=BilingualSettings(primary_language="de", secondary_language="en")
    )
    harness = build_harness(markdown='<p data-lang-primary="de">Bonjour</p>')

    with pytest.raises(GenerationFailedError) as excinfo:
        await harness.service.process(TEXT_SOURCE, options)

    assert excinfo.value.code == "bilingual_pairing_mismatch"


async def test_bilingual_pairing_passes_options_through() -> None:
    options = GenerationOptions(
        bilingual=BilingualSettings(primary_language="de", secondary_language="en")
    )
    paired = '<p data-lang-primary="de">Bonjour</p><p data-lang-secondary="en">Good day</p>'
    harness = build_harness(markdown=paired)

    await harness.service.process(TEXT_SOURCE, options)

    assert harness.generator.options_seen[0] == options
    assert harness.renderer.calls == 1


async def test_template_denied_before_renderer_runs() -> None:
    harness = build_harness(deny_template=True)

    with pytest.raises(TemplateNotAllowedError):
        await harness.service.process(
            TEXT_SOURCE, GenerationOptions(template_name="../../etc/passwd")
        )

    assert harness.renderer.calls == 0


async def test_renderer_crash_maps_to_rendering_error() -> None:
    harness = build_harness(render_fail=True)

    with pytest.raises(RenderingFailedError):
        await harness.service.process(TEXT_SOURCE, GenerationOptions())


async def test_non_utf8_html_payload_rejected() -> None:
    harness = build_harness(payload=b"\xff\xfe\x00broken")

    with pytest.raises(RenderingFailedError):
        await harness.service.process(TEXT_SOURCE, GenerationOptions())


async def test_pdf_bytes_pass_through_undecoded() -> None:
    harness = build_harness(payload=b"%PDF-1.4\xff\xfe")

    rendered = await harness.service.process(TEXT_SOURCE, GenerationOptions(), OutputFormat.pdf)

    assert rendered.payload.startswith(b"%PDF-1.4")
    assert harness.sanitizer.calls == 0
