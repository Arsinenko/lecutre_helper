"""FastAPI dependency wiring (Phase 6).

This is the **only** module that imports concrete adapters and binds them to
the core :class:`~lecture_helper.services.lecture_processing.LectureProcessingService`
via FastAPI ``Depends``.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from pydantic import ValidationError

from lecture_helper.adapters.generation.openai_notes import OpenAIChatNoteGenerator
from lecture_helper.adapters.rendering import (
    DispatchingDocumentRenderer,
    JinjaHTMLRenderer,
    MarkdownNoteParser,
    Nh3HTMLSanitizer,
    WeasyPrintRenderer,
)
from lecture_helper.adapters.settings import OpenAISettings
from lecture_helper.adapters.transcription.openai_whisper import OpenAIWhisperTranscriber
from lecture_helper.api.settings import ApiSettings
from lecture_helper.domain.errors import ConfigurationError
from lecture_helper.domain.interfaces import (
    AudioTranscriber,
    DocumentRenderer,
    HTMLSanitizer,
    NoteGenerator,
    NoteParser,
    TemplateRegistry,
)
from lecture_helper.services.audio_validator import AudioValidator
from lecture_helper.services.lecture_processing import LectureProcessingService
from lecture_helper.templates.registry import StaticTemplateRegistry


class _PreSanitizedDocumentPassthrough:
    """No-op post-render sanitizer when ``JinjaHTMLRenderer`` already sanitized body HTML.

    ``JinjaHTMLRenderer`` applies :class:`Nh3HTMLSanitizer` to all LLM-generated
    Markdown HTML *before* inserting it into the trusted standalone template
    wrapper (which contains inlined CSS/JS). Passing ``Nh3HTMLSanitizer`` a
    second time over the finished document would strip the template's own
    ``<style>``/``<script>``/``<button>`` chrome.
    """

    def sanitize(self, html: str) -> str:
        return html


@lru_cache(maxsize=1)
def get_openai_settings() -> OpenAISettings:
    """Load OpenAI settings once from environment variables / ``.env``.

    Raises :class:`ConfigurationError` (mapped to 503) when required environment
    variables are missing or invalid, so misconfiguration never surfaces as an
    opaque 500 (issue B5).
    """
    try:
        return OpenAISettings()  # type: ignore[call-arg]
    except ValidationError as exc:
        msg = (
            "OpenAI configuration is invalid or incomplete; "
            "check OPENAI_API_KEY and related environment variables"
        )
        raise ConfigurationError(msg, code="configuration_error") from exc


@lru_cache(maxsize=1)
def get_api_settings() -> ApiSettings:
    """Load API-layer settings once from environment variables / ``.env``."""
    return ApiSettings()


def get_audio_validator(
    settings: Annotated[ApiSettings, Depends(get_api_settings)],
) -> AudioValidator:
    """Provide the audio validator bounded by ``MAX_UPLOAD_BYTES`` (issue B1)."""
    return AudioValidator(max_bytes=settings.max_upload_bytes)


def get_template_registry() -> TemplateRegistry:
    """Provide the allowlist-backed template registry."""
    return StaticTemplateRegistry()


def get_note_parser() -> NoteParser:
    """Provide the Phase 3 contract Markdown parser."""
    return MarkdownNoteParser()


def get_html_sanitizer() -> HTMLSanitizer:
    """Provide the post-render sanitizer slot for ``LectureProcessingService``."""
    return _PreSanitizedDocumentPassthrough()


def get_transcriber(
    settings: Annotated[OpenAISettings, Depends(get_openai_settings)],
) -> AudioTranscriber:
    """Provide the OpenAI Whisper transcriber adapter."""
    return OpenAIWhisperTranscriber(settings)


def get_note_generator(
    settings: Annotated[OpenAISettings, Depends(get_openai_settings)],
) -> NoteGenerator:
    """Provide the OpenAI chat note generator adapter."""
    return OpenAIChatNoteGenerator(settings)


def get_document_renderer(
    registry: Annotated[TemplateRegistry, Depends(get_template_registry)],
) -> DocumentRenderer:
    """Provide the dispatching HTML/PDF renderer with body-level ``nh3`` sanitization."""
    html_renderer = JinjaHTMLRenderer(
        registry=registry,
        sanitizer=Nh3HTMLSanitizer(),
    )
    pdf_renderer = WeasyPrintRenderer(html_renderer=html_renderer)
    return DispatchingDocumentRenderer(
        html_renderer=html_renderer,
        pdf_renderer=pdf_renderer,
    )


def get_lecture_processing_service(
    transcriber: Annotated[AudioTranscriber, Depends(get_transcriber)],
    generator: Annotated[NoteGenerator, Depends(get_note_generator)],
    parser: Annotated[NoteParser, Depends(get_note_parser)],
    renderer: Annotated[DocumentRenderer, Depends(get_document_renderer)],
    validator: Annotated[AudioValidator, Depends(get_audio_validator)],
    sanitizer: Annotated[HTMLSanitizer, Depends(get_html_sanitizer)],
    templates: Annotated[TemplateRegistry, Depends(get_template_registry)],
) -> LectureProcessingService:
    """Assemble the core :class:`LectureProcessingService` from injected dependencies."""
    return LectureProcessingService(
        transcriber=transcriber,
        generator=generator,
        parser=parser,
        renderer=renderer,
        validator=validator,
        sanitizer=sanitizer,
        templates=templates,
    )
