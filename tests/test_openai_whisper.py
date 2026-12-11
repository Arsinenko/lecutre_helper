"""Unit tests for ``OpenAIWhisperTranscriber`` using ``httpx.MockTransport``."""

from __future__ import annotations

from io import BytesIO
from typing import BinaryIO, cast

import httpx
import pytest
from pydantic import SecretStr

from lecture_helper.adapters.settings import OpenAISettings, create_async_openai_client
from lecture_helper.adapters.transcription.openai_whisper import OpenAIWhisperTranscriber
from lecture_helper.domain.errors import AudioValidationError, TranscriptionFailedError
from lecture_helper.domain.interfaces import AudioTranscriber


def _settings(*, max_upload_bytes: int = 1024, max_retries: int = 0) -> OpenAISettings:
    return OpenAISettings(
        _env_file=None,  # type: ignore[call-arg]
        openai_api_key=SecretStr("sk-whisper-test"),
        openai_base_url="https://mock-openai.test/v1",
        openai_whisper_model="whisper-test-1",
        max_upload_bytes=max_upload_bytes,
        llm_timeout_seconds=10.0,
        llm_max_retries=max_retries,
    )


def _build_transcriber(
    handler: httpx.MockTransport,
    *,
    max_upload_bytes: int = 1024,
) -> tuple[OpenAIWhisperTranscriber, httpx.AsyncClient]:
    settings = _settings(max_upload_bytes=max_upload_bytes)
    http_client = httpx.AsyncClient(transport=handler)
    client = create_async_openai_client(settings, http_client=http_client)
    return OpenAIWhisperTranscriber(settings, client=client), http_client


def test_conforms_to_audio_transcriber_protocol() -> None:
    transport = httpx.MockTransport(lambda _req: httpx.Response(200, json={"text": "ok"}))
    transcriber, _ = _build_transcriber(transport)
    assert isinstance(transcriber, AudioTranscriber)


async def test_transcribe_happy_path_rewinds_seekable_stream_and_sanitises_filename() -> None:
    seen_requests: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        return httpx.Response(200, json={"text": "  Marginal utility declines with consumption.  "})

    transcriber, http_client = _build_transcriber(httpx.MockTransport(handle))
    stream = BytesIO(b"ID3-fake-audio-bytes")
    stream.seek(len(b"ID3-fake-audio-bytes"))  # Move to EOF to verify rewind guard.

    async with http_client:
        result = await transcriber.transcribe(stream, filename="../../uploads/lecture_01.mp3")

    assert result == "Marginal utility declines with consumption."
    assert len(seen_requests) == 1
    req = seen_requests[0]
    assert req.url.path == "/v1/audio/transcriptions"
    assert req.headers["authorization"] == "Bearer sk-whisper-test"
    body = req.content.decode("latin-1")
    assert 'name="model"' in body
    assert "whisper-test-1" in body
    assert 'filename="lecture_01.mp3"' in body
    assert "../../uploads/" not in body
    assert "ID3-fake-audio-bytes" in body


async def test_transcribe_handles_non_seekable_stream() -> None:
    class _NonSeekableStream:
        def __init__(self, data: bytes) -> None:
            self._data = data
            self._offset = 0

        def seekable(self) -> bool:
            return False

        def read(self, size: int = -1) -> bytes:
            if size < 0:
                chunk = self._data[self._offset :]
                self._offset = len(self._data)
                return chunk
            chunk = self._data[self._offset : self._offset + size]
            self._offset += len(chunk)
            return chunk

    def handle(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"text": "Streamed lecture audio."})

    transcriber, http_client = _build_transcriber(httpx.MockTransport(handle))
    stream = cast(BinaryIO, _NonSeekableStream(b"raw-pcm-chunk"))

    async with http_client:
        result = await transcriber.transcribe(stream, filename="clip.wav")

    assert result == "Streamed lecture audio."


async def test_empty_audio_rejected_before_network_call() -> None:
    calls = 0

    def handle(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={"text": "never"})

    transcriber, http_client = _build_transcriber(httpx.MockTransport(handle))
    async with http_client:
        with pytest.raises(AudioValidationError) as excinfo:
            await transcriber.transcribe(BytesIO(b""), filename="empty.mp3")

    assert excinfo.value.code == "audio_empty"
    assert calls == 0


async def test_oversize_audio_rejected_before_network_call() -> None:
    calls = 0

    def handle(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={"text": "never"})

    transcriber, http_client = _build_transcriber(httpx.MockTransport(handle), max_upload_bytes=16)
    async with http_client:
        with pytest.raises(AudioValidationError) as excinfo:
            await transcriber.transcribe(BytesIO(b"x" * 17), filename="huge.mp3")

    assert excinfo.value.code == "audio_too_large"
    assert calls == 0


async def test_missing_filename_rejected() -> None:
    transcriber, http_client = _build_transcriber(
        httpx.MockTransport(lambda _req: httpx.Response(200, json={"text": "x"}))
    )
    async with http_client:
        with pytest.raises(AudioValidationError) as excinfo:
            await transcriber.transcribe(BytesIO(b"abc"), filename="   ")

    assert excinfo.value.code == "audio_missing_filename"


async def test_empty_transcript_from_backend_raises_domain_error() -> None:
    transcriber, http_client = _build_transcriber(
        httpx.MockTransport(lambda _req: httpx.Response(200, json={"text": "   "}))
    )
    async with http_client:
        with pytest.raises(TranscriptionFailedError) as excinfo:
            await transcriber.transcribe(BytesIO(b"audio"), filename="lecture.mp3")

    assert excinfo.value.code == "transcription_empty"


@pytest.mark.parametrize(
    ("status_code", "expected_code"),
    [
        (429, "transcription_rate_limited"),
        (502, "transcription_upstream_error"),
    ],
)
async def test_http_errors_map_to_transcription_failed_error(
    status_code: int, expected_code: str
) -> None:
    def handle(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json={"error": {"message": "upstream failure"}})

    transcriber, http_client = _build_transcriber(httpx.MockTransport(handle))
    async with http_client:
        with pytest.raises(TranscriptionFailedError) as excinfo:
            await transcriber.transcribe(BytesIO(b"audio"), filename="lecture.mp3")

    assert excinfo.value.code == expected_code


async def test_timeout_maps_to_transcription_timeout() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    transcriber, http_client = _build_transcriber(httpx.MockTransport(handle))
    async with http_client:
        with pytest.raises(TranscriptionFailedError) as excinfo:
            await transcriber.transcribe(BytesIO(b"audio"), filename="lecture.mp3")

    assert excinfo.value.code == "transcription_timeout"


async def test_connection_error_maps_to_transcription_connection_error() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    transcriber, http_client = _build_transcriber(httpx.MockTransport(handle))
    async with http_client:
        with pytest.raises(TranscriptionFailedError) as excinfo:
            await transcriber.transcribe(BytesIO(b"audio"), filename="lecture.mp3")

    assert excinfo.value.code == "transcription_connection_error"
