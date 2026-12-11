"""Typed provider wiring for the pipeline (Phase 2 contracts, Phase 4-6 concretes).

Only the *shape* of the wiring is fixed here so that ``api/deps.py`` (Phase 6) can
depend on it and inject concrete adapters.  Components that have no implementation
yet are wired with :func:`unwired`, which fails loudly with a machine-readable
``adapter_not_wired`` code instead of silently degrading.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Final, Never

from lecture_helper.domain.errors import LectureHelperError
from lecture_helper.domain.interfaces import (
    AudioTranscriber,
    DocumentRenderer,
    HTMLSanitizer,
    NoteGenerator,
    NoteParser,
    TemplateRegistry,
)
from lecture_helper.services.audio_validator import AudioValidator
from lecture_helper.services.lecture_processing import (
    DEFAULT_MIN_TRANSCRIPT_CHARS,
    LectureProcessingService,
)

COMPONENT_NAMES: Final[tuple[str, ...]] = (
    "transcriber",
    "generator",
    "parser",
    "renderer",
    "sanitizer",
    "templates",
    "validator",
)


def unwired(component: str) -> Callable[[], Never]:
    """Placeholder provider for an adapter implemented in a later phase."""

    def _factory() -> Never:
        msg = f"the {component} adapter is not wired yet"
        raise LectureHelperError(msg, code="adapter_not_wired")

    return _factory


def default_validator() -> AudioValidator:
    """Audio validation is pure logic, available from Phase 2 onwards."""
    return AudioValidator()


@dataclass(frozen=True)
class PipelineProviders:
    """Zero-argument factories for every collaborator of the processing service."""

    transcriber: Callable[[], AudioTranscriber]
    generator: Callable[[], NoteGenerator]
    parser: Callable[[], NoteParser]
    renderer: Callable[[], DocumentRenderer]
    sanitizer: Callable[[], HTMLSanitizer]
    templates: Callable[[], TemplateRegistry]
    validator: Callable[[], AudioValidator]


def default_providers() -> PipelineProviders:
    """All-unwired bundle; phases 4-6 swap each factory for a concrete adapter."""
    return PipelineProviders(
        transcriber=unwired("transcriber"),
        generator=unwired("generator"),
        parser=unwired("parser"),
        renderer=unwired("renderer"),
        sanitizer=unwired("sanitizer"),
        templates=unwired("templates"),
        validator=default_validator,
    )


def build_service(
    providers: PipelineProviders,
    *,
    min_transcript_chars: int = DEFAULT_MIN_TRANSCRIPT_CHARS,
) -> LectureProcessingService:
    """Instantiate the core service from a provider bundle (FastAPI-ready seam)."""
    return LectureProcessingService(
        transcriber=providers.transcriber(),
        generator=providers.generator(),
        parser=providers.parser(),
        renderer=providers.renderer(),
        validator=providers.validator(),
        sanitizer=providers.sanitizer(),
        templates=providers.templates(),
        min_transcript_chars=min_transcript_chars,
    )
