"""Domain exception hierarchy with machine-readable codes for the API error mapper."""

from typing import ClassVar


class LectureHelperError(Exception):
    """Base class for every domain-level failure."""

    default_code: ClassVar[str] = "internal_error"

    def __init__(self, message: str = "", *, code: str | None = None) -> None:
        super().__init__(message)
        self.code = code or self.default_code


class AudioValidationError(LectureHelperError):
    """Raised for disallowed mime, extension mismatch, oversize or empty audio."""

    default_code: ClassVar[str] = "audio_invalid"


class InvalidRequestError(LectureHelperError):
    """Raised when the request itself is structurally invalid.

    Covers the wrong source combination (``file`` XOR ``text``), invalid generation
    options, and malformed bilingual settings.  Sub-codes such as ``invalid_source``,
    ``options_validation`` and ``bilingual_invalid`` keep the API envelope stable while
    letting clients branch on the reason (issue B2).
    """

    default_code: ClassVar[str] = "invalid_request"


class ConfigurationError(LectureHelperError):
    """Raised when the service is misconfigured (e.g. missing credentials).

    Mapped to 503 so a missing ``OPENAI_API_KEY`` never surfaces as an opaque 500
    (issue B5).
    """

    default_code: ClassVar[str] = "configuration_error"


class EmptyTranscriptError(LectureHelperError):
    """Raised when a transcript is missing or too short to be useful."""

    default_code: ClassVar[str] = "empty_transcript"


class TranscriptionFailedError(LectureHelperError):
    """Raised when the transcription backend fails or returns nothing usable."""

    default_code: ClassVar[str] = "transcription_failed"


class GenerationFailedError(LectureHelperError):
    """Raised when note generation fails or violates the LLM output contract."""

    default_code: ClassVar[str] = "generation_failed"


class TemplateNotAllowedError(LectureHelperError):
    """Raised when a template name is outside the registry allowlist."""

    default_code: ClassVar[str] = "template_not_allowed"


class RenderingFailedError(LectureHelperError):
    """Raised when HTML/PDF rendering of a valid document fails."""

    default_code: ClassVar[str] = "rendering_failed"
