"""Domain error to HTTP status code mapping for the FastAPI layer (Phase 6)."""

from __future__ import annotations

from typing import Final

from fastapi import Request, status
from fastapi.responses import JSONResponse

from lecture_helper.domain.errors import (
    AudioValidationError,
    EmptyTranscriptError,
    GenerationFailedError,
    LectureHelperError,
    RenderingFailedError,
    TemplateNotAllowedError,
    TranscriptionFailedError,
)

_AUDIO_413_CODES: Final[frozenset[str]] = frozenset({"audio_too_large"})
_AUDIO_415_CODES: Final[frozenset[str]] = frozenset(
    {
        "audio_unsupported_extension",
        "audio_unsupported_mime",
        "audio_mime_mismatch",
    }
)


def domain_error_to_http_status(exc: LectureHelperError) -> int:
    """Map a domain exception (and its machine-readable ``code``) to an HTTP status."""
    if isinstance(exc, AudioValidationError):
        if exc.code in _AUDIO_413_CODES:
            return status.HTTP_413_CONTENT_TOO_LARGE
        if exc.code in _AUDIO_415_CODES:
            return status.HTTP_415_UNSUPPORTED_MEDIA_TYPE
        return status.HTTP_400_BAD_REQUEST
    if isinstance(exc, EmptyTranscriptError):
        return status.HTTP_400_BAD_REQUEST
    if isinstance(exc, TemplateNotAllowedError):
        return status.HTTP_422_UNPROCESSABLE_CONTENT
    if isinstance(exc, (TranscriptionFailedError, GenerationFailedError)):
        return status.HTTP_502_BAD_GATEWAY
    if isinstance(exc, RenderingFailedError):
        return status.HTTP_500_INTERNAL_SERVER_ERROR
    return status.HTTP_500_INTERNAL_SERVER_ERROR


async def lecture_helper_error_handler(_request: Request, exc: LectureHelperError) -> JSONResponse:
    """FastAPI exception handler turning domain errors into structured JSON responses."""
    return JSONResponse(
        status_code=domain_error_to_http_status(exc),
        content={"detail": str(exc), "code": exc.code},
    )
