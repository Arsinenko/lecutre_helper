"""OpenAI Whisper audio transcription adapter (Phase 4)."""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import BinaryIO, Final

import openai
from openai import AsyncOpenAI

from lecture_helper.adapters.settings import OpenAISettings, create_async_openai_client
from lecture_helper.domain.errors import AudioValidationError, TranscriptionFailedError

_READ_CHUNK_BYTES: Final = 64 * 1024


def _sanitise_filename(filename: str) -> str:
    """Strip directory components so raw paths never reach multipart headers."""
    safe = PurePosixPath(filename.replace("\\", "/")).name.strip()
    if not safe or safe in {".", ".."}:
        msg = "audio filename must not be empty"
        raise AudioValidationError(msg, code="audio_missing_filename")
    return safe


def _read_bounded_audio(audio_source: BinaryIO, *, max_bytes: int) -> bytes:
    """Rewind a seekable stream and read at most ``max_bytes + 1`` bytes safely."""
    try:
        if audio_source.seekable():
            audio_source.seek(0)
    except (OSError, ValueError) as exc:
        msg = "failed to rewind audio stream"
        raise TranscriptionFailedError(msg, code="transcription_read_error") from exc

    buffer = bytearray()
    limit = max_bytes + 1
    try:
        while len(buffer) < limit:
            remaining = limit - len(buffer)
            chunk = audio_source.read(min(_READ_CHUNK_BYTES, remaining))
            if not chunk:
                break
            buffer.extend(chunk)
    except (OSError, ValueError) as exc:
        msg = "failed to read audio stream"
        raise TranscriptionFailedError(msg, code="transcription_read_error") from exc

    if not buffer:
        msg = "audio upload is empty"
        raise AudioValidationError(msg, code="audio_empty")
    if len(buffer) > max_bytes:
        msg = f"audio upload exceeds {max_bytes} bytes"
        raise AudioValidationError(msg, code="audio_too_large")
    return bytes(buffer)


def _decode_transcription_response(response: object) -> str:
    """Extract UTF-8 text from an OpenAI-compatible transcription response."""
    if isinstance(response, str):
        text = response
    elif isinstance(response, bytes):
        try:
            text = response.decode("utf-8")
        except UnicodeDecodeError as exc:
            msg = "transcription response is not valid UTF-8"
            raise TranscriptionFailedError(msg, code="transcription_decode_error") from exc
    else:
        raw_text = getattr(response, "text", None)
        if not isinstance(raw_text, str):
            msg = "transcription backend returned an unexpected payload"
            raise TranscriptionFailedError(msg, code="transcription_invalid_response")
        text = raw_text

    cleaned = text.strip()
    if not cleaned:
        msg = "transcription backend returned empty text"
        raise TranscriptionFailedError(msg, code="transcription_empty")
    return cleaned


class OpenAIWhisperTranscriber:
    """``AudioTranscriber`` adapter backed by an OpenAI-compatible Whisper endpoint."""

    def __init__(
        self,
        settings: OpenAISettings,
        *,
        client: AsyncOpenAI | None = None,
    ) -> None:
        self._settings = settings
        self._client = client or create_async_openai_client(settings)

    async def transcribe(self, audio_source: BinaryIO, *, filename: str) -> str:
        """Transcribe an audio byte stream into UTF-8 plain text."""
        safe_filename = _sanitise_filename(filename)
        payload = _read_bounded_audio(audio_source, max_bytes=self._settings.max_upload_bytes)

        try:
            response = await self._client.audio.transcriptions.create(
                model=self._settings.openai_whisper_model,
                file=(safe_filename, payload),
            )
        except openai.APITimeoutError as exc:
            msg = "audio transcription request timed out"
            raise TranscriptionFailedError(msg, code="transcription_timeout") from exc
        except openai.RateLimitError as exc:
            msg = "audio transcription rate limit exceeded"
            raise TranscriptionFailedError(msg, code="transcription_rate_limited") from exc
        except openai.APIStatusError as exc:
            msg = f"audio transcription upstream returned HTTP {exc.status_code}"
            raise TranscriptionFailedError(msg, code="transcription_upstream_error") from exc
        except openai.APIConnectionError as exc:
            msg = "could not connect to audio transcription upstream"
            raise TranscriptionFailedError(msg, code="transcription_connection_error") from exc
        except openai.OpenAIError as exc:
            msg = "audio transcription upstream request failed"
            raise TranscriptionFailedError(msg, code="transcription_upstream_error") from exc

        return _decode_transcription_response(response)
