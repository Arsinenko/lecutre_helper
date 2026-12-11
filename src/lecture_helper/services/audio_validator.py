"""Audio submission validation (Phase 2).

Pure business logic: a fixed mime/extension allowlist, extension↔mime agreement,
size limits and a non-empty guard.  No filesystem access, no mime sniffing — the
API layer (Phase 6) reports the declared mime and the byte count measured while
spooling the upload.
"""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import Final

from lecture_helper.domain.errors import AudioValidationError

DEFAULT_MAX_BYTES: Final = 25 * 1024 * 1024
"""Whisper upload ceiling; chunked long-audio support is deferred (plan risk #2)."""

_EXT_TO_MIMES: Final[dict[str, tuple[str, ...]]] = {
    # First entry of every tuple is the canonical mime we forward to the transcriber.
    "mp3": ("audio/mpeg", "audio/mp3"),
    "mp4": ("audio/mp4", "audio/m4a"),
    "m4a": ("audio/mp4", "audio/x-m4a"),
    "wav": ("audio/wav", "audio/x-wav"),
    "webm": ("audio/webm", "video/webm"),
    "ogg": ("audio/ogg", "application/ogg"),
    "opus": ("audio/ogg", "audio/opus"),
    "flac": ("audio/flac", "audio/x-flac"),
}

ALLOWED_MIME_TYPES: Final[frozenset[str]] = frozenset(
    mime for mimes in _EXT_TO_MIMES.values() for mime in mimes
)


def _extension_of(filename: str) -> str:
    return PurePosixPath(filename.replace("\\", "/")).suffix.lower().lstrip(".")


def _normalise_mime(declared_mime: str | None) -> str | None:
    if declared_mime is None:
        return None
    return declared_mime.partition(";")[0].strip().lower()


class AudioValidator:
    """Validates an audio submission against the allowlist and returns its canonical mime.

    Raises :class:`AudioValidationError` carrying a machine-readable ``code`` so the
    API error mapper (Phase 6) can pick 413 vs 415 vs 400 without string matching.
    """

    def __init__(self, *, max_bytes: int = DEFAULT_MAX_BYTES, min_bytes: int = 1) -> None:
        if max_bytes < min_bytes:
            msg = "max_bytes must be greater than or equal to min_bytes"
            raise ValueError(msg)
        self.max_bytes = max_bytes
        self.min_bytes = min_bytes

    def validate(
        self,
        *,
        filename: str,
        declared_mime: str | None = None,
        size_bytes: int | None = None,
    ) -> str:
        """Validate metadata cheaply and return the canonical mime type.

        ``size_bytes`` is the already-measured upload size; pass ``None`` when the
        stream has not been spooled yet (the stream guard still applies later).
        """
        self.validate_size(size_bytes)

        extension = _extension_of(filename)
        if not extension:
            msg = "audio uploads require a filename with a known extension"
            raise AudioValidationError(msg, code="audio_missing_extension")

        allowed_mimes = _EXT_TO_MIMES.get(extension)
        if allowed_mimes is None:
            msg = f"audio extension {extension!r} is not in the allowlist"
            raise AudioValidationError(msg, code="audio_unsupported_extension")

        declared = _normalise_mime(declared_mime)
        if declared is None:
            return allowed_mimes[0]
        if declared not in ALLOWED_MIME_TYPES:
            msg = f"declared audio mime {declared!r} is not in the allowlist"
            raise AudioValidationError(msg, code="audio_unsupported_mime")
        if declared not in allowed_mimes:
            msg = f"declared mime {declared!r} disagrees with extension {extension!r}"
            raise AudioValidationError(msg, code="audio_mime_mismatch")
        return declared

    def validate_size(self, size_bytes: int | None) -> None:
        """Reject empty or oversized payloads."""
        if size_bytes is None:
            return
        if size_bytes < self.min_bytes:
            msg = "audio upload is empty"
            raise AudioValidationError(msg, code="audio_empty")
        if size_bytes > self.max_bytes:
            msg = f"audio upload exceeds {self.max_bytes} bytes"
            raise AudioValidationError(msg, code="audio_too_large")
