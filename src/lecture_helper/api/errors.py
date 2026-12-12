"""Domain error to HTTP status code mapping (Phase 6) and error-envelope normalisation (B2)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Final

from fastapi import Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from lecture_helper.domain.errors import (
    AudioValidationError,
    ConfigurationError,
    EmptyTranscriptError,
    GenerationFailedError,
    InvalidRequestError,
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
    if isinstance(exc, InvalidRequestError):
        if exc.code == "invalid_source":
            return status.HTTP_400_BAD_REQUEST
        return status.HTTP_422_UNPROCESSABLE_CONTENT
    if isinstance(exc, ConfigurationError):
        return status.HTTP_503_SERVICE_UNAVAILABLE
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


def _format_validation_errors(errors: Sequence[Any]) -> str:
    """Render FastAPI validation error entries as one human-readable string."""
    parts: list[str] = []
    for err in errors:
        location = ".".join(str(part) for part in err.get("loc", ()))
        message = str(err.get("msg", "invalid value"))
        parts.append(f"{location}: {message}" if location else message)
    return "; ".join(parts) or "invalid request"


async def request_validation_error_handler(
    _request: Request, exc: RequestValidationError
) -> JSONResponse:
    """Normalise FastAPI request-validation failures into the standard envelope (B2)."""
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={
            "detail": _format_validation_errors(exc.errors()),
            "code": "request_validation",
        },
    )


async def http_exception_handler(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
    """Normalise plain HTTP exceptions (e.g. 404/405) into the standard envelope (B2)."""
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": str(exc.detail), "code": f"http_error_{exc.status_code}"},
    )
