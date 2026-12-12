"""Domain exception hierarchy and machine-readable code tests."""

import pytest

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

ERROR_CODES: list[tuple[type[LectureHelperError], str]] = [
    (AudioValidationError, "audio_invalid"),
    (InvalidRequestError, "invalid_request"),
    (ConfigurationError, "configuration_error"),
    (EmptyTranscriptError, "empty_transcript"),
    (TemplateNotAllowedError, "template_not_allowed"),
    (TranscriptionFailedError, "transcription_failed"),
    (GenerationFailedError, "generation_failed"),
    (RenderingFailedError, "rendering_failed"),
]


def test_all_domain_errors_descend_from_base() -> None:
    for error_class, _ in ERROR_CODES:
        assert issubclass(error_class, LectureHelperError)
        assert issubclass(error_class, Exception)


@pytest.mark.parametrize(("error_class", "expected_code"), ERROR_CODES)
def test_default_machine_readable_codes(
    error_class: type[LectureHelperError], expected_code: str
) -> None:
    error = error_class("boom")
    assert error.code == expected_code


def test_code_can_be_overridden_for_specific_reasons() -> None:
    error = AudioValidationError("mime not allowed", code="audio_mime")
    assert error.code == "audio_mime"
    assert str(error) == "mime not allowed"
