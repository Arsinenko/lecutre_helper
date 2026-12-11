"""Core orchestration service (Phase 2).

:class:`LectureProcessingService` depends **only** on the domain models, the domain
error hierarchy and the ``typing.Protocol`` abstractions from Phase 1 — no concrete
adapter, third-party library or filesystem access.  Concrete wiring is deferred to
``services/pipeline.py`` (contracts here) and ``api/deps.py`` (Phase 6).
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import BinaryIO, Final

from lecture_helper.domain.errors import (
    AudioValidationError,
    EmptyTranscriptError,
    GenerationFailedError,
    LectureHelperError,
    RenderingFailedError,
    TranscriptionFailedError,
)
from lecture_helper.domain.interfaces import (
    AudioTranscriber,
    DocumentRenderer,
    HTMLSanitizer,
    NoteGenerator,
    NoteParser,
    TemplateRegistry,
)
from lecture_helper.domain.models import (
    AudioSource,
    GenerationOptions,
    LectureSource,
    NoteDocument,
    OutputFormat,
    RenderedDocument,
    TextSource,
)
from lecture_helper.services.audio_validator import AudioValidator
from lecture_helper.services.document_serialization import document_to_markdown

_MEDIA_TYPES: Final[dict[OutputFormat, str]] = {
    OutputFormat.html: "text/html",
    OutputFormat.pdf: "application/pdf",
}

_FILE_SUFFIXES: Final[dict[OutputFormat, str]] = {
    OutputFormat.html: "html",
    OutputFormat.pdf: "pdf",
}

_LANG_PRIMARY_ATTR: Final = 'data-lang-primary="'
_LANG_SECONDARY_ATTR: Final = 'data-lang-secondary="'

DEFAULT_MIN_TRANSCRIPT_CHARS: Final = 40


def _slugify(value: str, *, limit: int = 80) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:limit].rstrip("-") or "lecture"


class LectureProcessingService:
    """Turns a lecture submission (text or audio) into a :class:`RenderedDocument`.

    Pipeline order: validate audio → transcribe → generate → parse & validate
    structure → apply business rules → resolve template → render → sanitize.
    """

    def __init__(
        self,
        *,
        transcriber: AudioTranscriber,
        generator: NoteGenerator,
        parser: NoteParser,
        renderer: DocumentRenderer,
        validator: AudioValidator,
        sanitizer: HTMLSanitizer,
        templates: TemplateRegistry,
        min_transcript_chars: int = DEFAULT_MIN_TRANSCRIPT_CHARS,
    ) -> None:
        if min_transcript_chars < 1:
            msg = "min_transcript_chars must be at least 1"
            raise ValueError(msg)
        self._transcriber = transcriber
        self._generator = generator
        self._parser = parser
        self._renderer = renderer
        self._validator = validator
        self._sanitizer = sanitizer
        self._templates = templates
        self._min_transcript_chars = min_transcript_chars

    async def process(
        self,
        source: LectureSource,
        options: GenerationOptions,
        output_format: OutputFormat = OutputFormat.html,
        *,
        audio: BinaryIO | None = None,
        declared_mime: str | None = None,
        size_bytes: int | None = None,
    ) -> RenderedDocument:
        """Run the full pipeline for one lecture submission."""
        transcript = await self._transcript(
            source, audio=audio, declared_mime=declared_mime, size_bytes=size_bytes
        )
        markdown = await self._generate_markdown(transcript, options)
        self._enforce_bilingual_pairing(markdown, options)
        document = self._parse_document(markdown)
        document = self._apply_content_rules(document, options)
        payload = self._render(document_to_markdown(document), options.template_name, output_format)
        return RenderedDocument(
            media_type=_MEDIA_TYPES[output_format],
            filename=_slugify(f"{document.title} {document.unit}")
            + f".{_FILE_SUFFIXES[output_format]}",
            payload=payload,
        )

    async def _transcript(
        self,
        source: LectureSource,
        *,
        audio: BinaryIO | None,
        declared_mime: str | None,
        size_bytes: int | None,
    ) -> str:
        if isinstance(source, TextSource):
            transcript = source.text
        else:
            transcript = await self._transcribe(
                source,
                audio=audio,
                declared_mime=declared_mime,
                size_bytes=size_bytes,
            )
        self._ensure_useful_transcript(transcript)
        return transcript

    async def _transcribe(
        self,
        source: AudioSource,
        *,
        audio: BinaryIO | None,
        declared_mime: str | None,
        size_bytes: int | None,
    ) -> str:
        if audio is None:
            msg = "an audio stream is required for audio submissions"
            raise AudioValidationError(msg, code="audio_stream_missing")
        filename = source.filename or PurePosixPath(source.audio_ref.replace("\\", "/")).name
        self._validator.validate(
            filename=filename, declared_mime=declared_mime, size_bytes=size_bytes
        )
        try:
            transcript = await self._transcriber.transcribe(audio, filename=filename)
        except LectureHelperError:
            raise
        except Exception as exc:
            msg = "audio transcription failed"
            raise TranscriptionFailedError(msg) from exc
        self._ensure_useful_transcript(transcript)
        return transcript

    def _ensure_useful_transcript(self, transcript: str) -> None:
        if len(transcript.strip()) < self._min_transcript_chars:
            msg = "transcript is too short to generate study notes"
            raise EmptyTranscriptError(msg)

    async def _generate_markdown(self, transcript: str, options: GenerationOptions) -> str:
        try:
            markdown = await self._generator.generate_markdown(transcript, options)
        except LectureHelperError as exc:
            if isinstance(exc, GenerationFailedError):
                raise
            raise GenerationFailedError(str(exc), code=exc.code) from exc
        except Exception as exc:
            msg = "note generation failed"
            raise GenerationFailedError(msg) from exc
        if not markdown.strip():
            msg = "note generation returned no usable content"
            raise GenerationFailedError(msg)
        return markdown

    def _enforce_bilingual_pairing(self, markdown: str, options: GenerationOptions) -> None:
        """Bilingual notes must pair every ``data-lang-primary`` block with a secondary one."""
        settings = options.bilingual
        if settings is None:
            return
        primary = markdown.count(_LANG_PRIMARY_ATTR)
        secondary = markdown.count(_LANG_SECONDARY_ATTR)
        if primary == 0 or secondary == 0 or primary != secondary:
            msg = "bilingual notes need paired data-lang-primary / data-lang-secondary blocks"
            raise GenerationFailedError(msg, code="bilingual_pairing_mismatch")

    def _parse_document(self, markdown: str) -> NoteDocument:
        try:
            document = self._parser.parse(markdown)
        except LectureHelperError:
            raise
        except Exception as exc:
            msg = "generated notes could not be parsed"
            raise GenerationFailedError(msg) from exc
        self._validate_structure(document)
        return document

    def _validate_structure(self, document: NoteDocument) -> None:
        for field in ("title", "unit", "topic"):
            if not getattr(document, field).strip():
                msg = f"generated notes are missing the {field} metadata header"
                raise GenerationFailedError(msg, code="missing_metadata")
        if not document.sections:
            msg = "generated notes contain no sections"
            raise GenerationFailedError(msg, code="empty_document")

    def _apply_content_rules(
        self, document: NoteDocument, options: GenerationOptions
    ) -> NoteDocument:
        """Diagrams are opt-in per domain (plan risk #3): strip them when disabled."""
        if not options.diagrams_enabled:
            for section in document.sections:
                section.blocks = [block for block in section.blocks if block.kind != "diagram"]
            document.sections = [section for section in document.sections if section.blocks]
        if not document.sections:
            msg = "generated notes contain no content after applying generation rules"
            raise GenerationFailedError(msg, code="empty_document")
        return document

    def _render(self, markdown: str, template_name: str, output_format: OutputFormat) -> bytes:
        """Resolve the template *before* rendering so traversal attempts never reach a renderer."""
        resolved = self._templates.resolve(template_name)
        try:
            payload = self._renderer.render(markdown, resolved, output_format)
        except LectureHelperError:
            raise
        except Exception as exc:
            msg = "document rendering failed"
            raise RenderingFailedError(msg) from exc
        if output_format is OutputFormat.html:
            return self._sanitize_payload(payload)
        return payload

    def _sanitize_payload(self, payload: bytes) -> bytes:
        try:
            html = payload.decode("utf-8")
        except UnicodeDecodeError as exc:
            msg = "generated HTML is not valid UTF-8"
            raise RenderingFailedError(msg) from exc
        return self._sanitizer.sanitize(html).encode("utf-8")
