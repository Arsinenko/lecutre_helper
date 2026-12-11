"""Unit tests for ``OpenAISettings`` and client construction (Phase 4)."""

from __future__ import annotations

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from lecture_helper.adapters.settings import (
    DEFAULT_CHAT_MODEL,
    DEFAULT_OPENAI_BASE_URL,
    DEFAULT_WHISPER_MODEL,
    OpenAISettings,
    create_async_openai_client,
)


def test_settings_load_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-secret-key")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://llm.example.test/v1/")
    monkeypatch.setenv("OPENAI_CHAT_MODEL", "gpt-4o-mini")
    monkeypatch.setenv("OPENAI_WHISPER_MODEL", "whisper-large-v3")
    monkeypatch.setenv("OPENAI_DIAGRAM_MODEL", "gpt-4o")
    monkeypatch.setenv("MAX_TRANSCRIPT_BYTES", "2048")
    monkeypatch.setenv("MAX_UPLOAD_BYTES", "4096")
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "45.5")
    monkeypatch.setenv("LLM_MAX_RETRIES", "1")
    monkeypatch.setenv("LLM_TEMPERATURE", "0.35")
    monkeypatch.setenv("LLM_MAX_TOKENS", "2048")

    settings = OpenAISettings(_env_file=None)  # type: ignore[call-arg]

    assert settings.openai_api_key.get_secret_value() == "sk-test-secret-key"
    assert "sk-test-secret-key" not in repr(settings)
    assert settings.openai_base_url == "https://llm.example.test/v1"
    assert settings.openai_chat_model == "gpt-4o-mini"
    assert settings.openai_whisper_model == "whisper-large-v3"
    assert settings.diagram_model == "gpt-4o"
    assert settings.max_transcript_bytes == 2048
    assert settings.max_upload_bytes == 4096
    assert settings.llm_timeout_seconds == 45.5
    assert settings.llm_max_retries == 1
    assert settings.llm_temperature == 0.35
    assert settings.llm_max_tokens == 2048


def test_settings_defaults_and_diagram_model_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (
        "OPENAI_BASE_URL",
        "OPENAI_CHAT_MODEL",
        "OPENAI_WHISPER_MODEL",
        "OPENAI_DIAGRAM_MODEL",
    ):
        monkeypatch.delenv(key, raising=False)

    settings = OpenAISettings(
        _env_file=None,  # type: ignore[call-arg]
        openai_api_key=SecretStr("sk-unit"),
    )

    assert settings.openai_base_url == DEFAULT_OPENAI_BASE_URL
    assert settings.openai_chat_model == DEFAULT_CHAT_MODEL
    assert settings.openai_whisper_model == DEFAULT_WHISPER_MODEL
    assert settings.diagram_model == DEFAULT_CHAT_MODEL


def test_blank_api_key_rejected() -> None:
    with pytest.raises(ValidationError):
        OpenAISettings(
            _env_file=None,  # type: ignore[call-arg]
            openai_api_key=SecretStr("   "),
        )


def test_non_http_base_url_rejected() -> None:
    with pytest.raises(ValidationError):
        OpenAISettings(
            _env_file=None,  # type: ignore[call-arg]
            openai_api_key=SecretStr("sk-unit"),
            openai_base_url="ftp://invalid.example/v1",
        )


async def test_create_async_openai_client_uses_injected_transport() -> None:
    settings = OpenAISettings(
        _env_file=None,  # type: ignore[call-arg]
        openai_api_key=SecretStr("sk-injected"),
        openai_base_url="https://mock.local/v1",
        llm_timeout_seconds=15.0,
        llm_max_retries=0,
    )
    transport = httpx.MockTransport(lambda _request: httpx.Response(200, json={}))
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = create_async_openai_client(settings, http_client=http_client)
        assert client.api_key == "sk-injected"
        assert str(client.base_url).rstrip("/") == "https://mock.local/v1"
        assert client.max_retries == 0
