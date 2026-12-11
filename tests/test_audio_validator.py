"""AudioValidator allowlist, size and mime-agreement rules."""

import pytest

from lecture_helper.domain.errors import AudioValidationError
from lecture_helper.services.audio_validator import AudioValidator


def test_accepts_known_extension_without_declared_mime() -> None:
    validator = AudioValidator()
    assert validator.validate(filename="Lecture.04.MP3") == "audio/mpeg"
    assert validator.validate(filename="uploads/lecture.wav", size_bytes=1024) == "audio/wav"


def test_declared_mime_must_agree_with_extension() -> None:
    validator = AudioValidator()
    assert (
        validator.validate(filename="a.mp3", declared_mime="audio/mpeg; codecs=mp3") == "audio/mpeg"
    )
    with pytest.raises(AudioValidationError) as excinfo:
        validator.validate(filename="a.mp3", declared_mime="audio/webm")
    assert excinfo.value.code == "audio_mime_mismatch"


def test_unsupported_extension_rejected() -> None:
    validator = AudioValidator()
    with pytest.raises(AudioValidationError) as excinfo:
        validator.validate(filename="lecture.txt")
    assert excinfo.value.code == "audio_unsupported_extension"


def test_extension_without_mime_rejected() -> None:
    validator = AudioValidator()
    with pytest.raises(AudioValidationError) as excinfo:
        validator.validate(filename="lecture")
    assert excinfo.value.code == "audio_missing_extension"


def test_unknown_declared_mime_rejected() -> None:
    validator = AudioValidator()
    with pytest.raises(AudioValidationError) as excinfo:
        validator.validate(filename="lecture.mp3", declared_mime="application/pdf")
    assert excinfo.value.code == "audio_unsupported_mime"


def test_oversize_and_empty_rejected_before_extension_checks() -> None:
    validator = AudioValidator(max_bytes=100)
    with pytest.raises(AudioValidationError) as oversize:
        validator.validate(filename="lecture.txt", size_bytes=101)
    assert oversize.value.code == "audio_too_large"
    with pytest.raises(AudioValidationError) as empty:
        validator.validate(filename="lecture.mp3", size_bytes=0)
    assert empty.value.code == "audio_empty"


def test_validator_requires_max_at_least_min() -> None:
    with pytest.raises(ValueError):
        AudioValidator(max_bytes=10, min_bytes=11)


def test_default_max_matches_whisper_ceiling() -> None:
    validator = AudioValidator()
    assert validator.max_bytes == 25 * 1024 * 1024
