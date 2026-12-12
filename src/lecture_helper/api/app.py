"""FastAPI application and HTTP endpoints (Phase 6)."""

from __future__ import annotations

import json
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, BinaryIO, Final, cast

from fastapi import Depends, FastAPI, File, Form, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse
from pydantic import ValidationError
from scalar_fastapi import get_scalar_api_reference
from starlette.exceptions import HTTPException as StarletteHTTPException

from lecture_helper.api.deps import (
    get_audio_validator,
    get_lecture_processing_service,
    get_openai_settings,
)
from lecture_helper.api.errors import (
    http_exception_handler,
    lecture_helper_error_handler,
    request_validation_error_handler,
)
from lecture_helper.domain.errors import (
    AudioValidationError,
    InvalidRequestError,
    LectureHelperError,
)
from lecture_helper.domain.models import (
    AudioSource,
    BilingualSettings,
    GenerationOptions,
    LectureSource,
    OutputFormat,
    TextSource,
)
from lecture_helper.services.audio_validator import AudioValidator
from lecture_helper.services.lecture_processing import LectureProcessingService

_SPOOL_MEMORY_LIMIT: Final = 1024 * 1024
_READ_CHUNK_BYTES: Final = 64 * 1024


def _parse_bilingual(raw: str | None) -> BilingualSettings | None:
    """Parse optional ``bilingual`` form field (JSON object or ``primary:secondary``)."""
    if raw is None or not raw.strip():
        return None
    cleaned = raw.strip()
    if cleaned.startswith("{"):
        try:
            payload = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            msg = "bilingual must be valid JSON or 'primary:secondary'"
            raise InvalidRequestError(msg, code="bilingual_invalid") from exc
        if not isinstance(payload, dict):
            msg = "bilingual JSON must be an object"
            raise InvalidRequestError(msg, code="bilingual_invalid")
        try:
            return BilingualSettings.model_validate(payload)
        except ValidationError as exc:
            raise InvalidRequestError(str(exc), code="bilingual_invalid") from exc

    parts = cleaned.split(":", maxsplit=1)
    if len(parts) != 2:
        msg = "bilingual must be JSON or 'primary:secondary' (e.g. 'es:en')"
        raise InvalidRequestError(msg, code="bilingual_invalid")
    try:
        return BilingualSettings(
            primary_language=parts[0].strip(), secondary_language=parts[1].strip()
        )
    except ValidationError as exc:
        raise InvalidRequestError(str(exc), code="bilingual_invalid") from exc


def _build_options(
    *,
    template: str,
    language: str,
    bilingual: str | None,
    subject: str | None,
    diagrams_enabled: bool,
    essentials_ratio: float,
) -> GenerationOptions:
    bilingual_settings = _parse_bilingual(bilingual)
    try:
        return GenerationOptions(
            language=language,
            bilingual=bilingual_settings,
            domain_subject=subject.strip() if subject and subject.strip() else None,
            template_name=template,
            diagrams_enabled=diagrams_enabled,
            essentials_ratio=essentials_ratio,
        )
    except ValidationError as exc:
        raise InvalidRequestError(str(exc), code="options_validation") from exc


async def _copy_upload_to_spool(
    upload: UploadFile,
    spool: tempfile.SpooledTemporaryFile[bytes],
    *,
    validator: AudioValidator,
) -> int:
    """Copy bounded audio bytes from ``upload`` into ``spool`` and return total size."""
    total = 0
    while True:
        chunk = await upload.read(_READ_CHUNK_BYTES)
        if not chunk:
            break
        total += len(chunk)
        if total > validator.max_bytes:
            msg = f"audio upload exceeds {validator.max_bytes} bytes"
            raise AudioValidationError(msg, code="audio_too_large")
        spool.write(chunk)
    validator.validate_size(total)
    spool.seek(0)
    return total


@asynccontextmanager
async def _spooled_upload(
    upload: UploadFile,
    *,
    validator: AudioValidator,
) -> AsyncIterator[tuple[BinaryIO, int]]:
    """Enforce upload size limits pre-read and yield a bounded spooled stream."""
    if upload.size is not None:
        validator.validate_size(upload.size)

    filename = upload.filename or ""
    # Validate extension and mime cheaply before reading the stream.
    validator.validate(filename=filename, declared_mime=upload.content_type, size_bytes=None)

    with tempfile.SpooledTemporaryFile(
        max_size=min(_SPOOL_MEMORY_LIMIT, validator.max_bytes),
        mode="w+b",
    ) as spool:
        total = await _copy_upload_to_spool(upload, spool, validator=validator)
        yield cast(BinaryIO, spool), total


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""
    application = FastAPI(
        title="Lecture Helper API",
        version="0.1.0",
    )
    application.add_exception_handler(
        LectureHelperError,
        lecture_helper_error_handler,  # type: ignore[arg-type]
    )
    application.add_exception_handler(
        RequestValidationError,
        request_validation_error_handler,  # type: ignore[arg-type]
    )
    application.add_exception_handler(
        StarletteHTTPException,
        http_exception_handler,  # type: ignore[arg-type]
    )

    @application.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @application.get("/readyz")
    async def readyz() -> dict[str, str]:
        """Report configuration readiness (issue B5).

        Calls the settings provider directly: raises ``ConfigurationError`` (503
        with code ``configuration_error``) when required environment variables are
        missing or invalid.  Never touches the network.
        """
        get_openai_settings()
        return {"status": "ready"}

    @application.get("/scalar", include_in_schema=False)
    async def scalar_docs() -> HTMLResponse:
        return get_scalar_api_reference(
            openapi_url=application.openapi_url or "/openapi.json",
            title=application.title,
        )

    @application.post("/notes")
    async def create_notes(
        service: Annotated[LectureProcessingService, Depends(get_lecture_processing_service)],
        validator: Annotated[AudioValidator, Depends(get_audio_validator)],
        file: Annotated[UploadFile | None, File()] = None,
        text: Annotated[str | None, Form()] = None,
        template: Annotated[str, Form()] = "default",
        output_format: Annotated[OutputFormat, Form(alias="format")] = OutputFormat.html,
        language: Annotated[str, Form()] = "en",
        bilingual: Annotated[str | None, Form()] = None,
        subject: Annotated[str | None, Form()] = None,
        diagrams_enabled: Annotated[bool, Form()] = False,
        essentials_ratio: Annotated[float, Form()] = 0.5,
    ) -> Response:
        has_file = file is not None
        has_text = text is not None and bool(text.strip())
        if has_file == has_text:
            msg = "provide exactly one of 'file' or 'text'"
            raise InvalidRequestError(msg, code="invalid_source")

        options = _build_options(
            template=template,
            language=language,
            bilingual=bilingual,
            subject=subject,
            diagrams_enabled=diagrams_enabled,
            essentials_ratio=essentials_ratio,
        )

        try:
            if file is not None:
                async with _spooled_upload(file, validator=validator) as (spool, size_bytes):
                    filename = file.filename or "upload"
                    source: LectureSource = AudioSource(audio_ref=filename, filename=filename)
                    rendered = await service.process(
                        source,
                        options,
                        output_format,
                        audio=spool,
                        declared_mime=file.content_type,
                        size_bytes=size_bytes,
                    )
            else:
                assert text is not None
                source = TextSource(text=text)
                rendered = await service.process(source, options, output_format)
        finally:
            if file is not None:
                await file.close()

        return Response(
            content=rendered.payload,
            media_type=rendered.media_type,
            headers={
                "Content-Disposition": f'attachment; filename="{rendered.filename}"',
            },
        )

    return application


app = create_app()
