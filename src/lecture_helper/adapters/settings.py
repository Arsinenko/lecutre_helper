"""Environment-driven settings for OpenAI-compatible adapters (Phase 4).

All credentials, endpoints and limits are loaded strictly from environment
variables (or a local ``.env`` file) via ``pydantic-settings`` — never hardcoded.
"""

from __future__ import annotations

from typing import cast

import httpx
from openai import AsyncOpenAI, DefaultAsyncHttpxClient
from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"
DEFAULT_CHAT_MODEL = "gpt-4o"
DEFAULT_WHISPER_MODEL = "whisper-1"
DEFAULT_MAX_TRANSCRIPT_BYTES = 1_048_576
DEFAULT_MAX_UPLOAD_BYTES = 26_214_400
DEFAULT_LLM_TIMEOUT_SECONDS = 120.0
DEFAULT_LLM_MAX_RETRIES = 2
DEFAULT_LLM_TEMPERATURE = 0.2
DEFAULT_LLM_MAX_TOKENS = 4096


class OpenAISettings(BaseSettings):
    """Configuration for OpenAI-compatible chat and Whisper transcription clients."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
    )

    openai_api_key: SecretStr
    openai_base_url: str = Field(default=DEFAULT_OPENAI_BASE_URL, min_length=1)
    openai_chat_model: str = Field(default=DEFAULT_CHAT_MODEL, min_length=1)
    openai_whisper_model: str = Field(default=DEFAULT_WHISPER_MODEL, min_length=1)
    openai_diagram_model: str | None = None

    max_transcript_bytes: int = Field(default=DEFAULT_MAX_TRANSCRIPT_BYTES, ge=1)
    max_upload_bytes: int = Field(default=DEFAULT_MAX_UPLOAD_BYTES, ge=1)
    llm_timeout_seconds: float = Field(default=DEFAULT_LLM_TIMEOUT_SECONDS, gt=0.0)
    llm_max_retries: int = Field(default=DEFAULT_LLM_MAX_RETRIES, ge=0)
    llm_temperature: float = Field(default=DEFAULT_LLM_TEMPERATURE, ge=0.0, le=2.0)
    llm_max_tokens: int = Field(default=DEFAULT_LLM_MAX_TOKENS, ge=256)

    @field_validator("openai_api_key")
    @classmethod
    def _api_key_not_blank(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            msg = "OPENAI_API_KEY must not be blank"
            raise ValueError(msg)
        return value

    @field_validator("openai_base_url")
    @classmethod
    def _valid_base_url(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned.startswith(("http://", "https://")):
            msg = "OPENAI_BASE_URL must start with http:// or https://"
            raise ValueError(msg)
        return cleaned.rstrip("/")

    @field_validator("openai_chat_model", "openai_whisper_model")
    @classmethod
    def _model_id_not_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            msg = "model identifier must not be blank"
            raise ValueError(msg)
        return cleaned

    @field_validator("openai_diagram_model")
    @classmethod
    def _normalise_optional_model(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @property
    def diagram_model(self) -> str:
        """Model used by the optional diagram sub-agent (defaults to chat model)."""
        return self.openai_diagram_model or self.openai_chat_model


def create_async_openai_client(
    settings: OpenAISettings,
    *,
    http_client: httpx.AsyncClient | DefaultAsyncHttpxClient | None = None,
) -> AsyncOpenAI:
    """Build an ``AsyncOpenAI`` client wired from :class:`OpenAISettings`.

    Accepting an optional ``http_client`` lets tests inject an ``httpx.MockTransport``
    without touching live network endpoints.
    """
    # AsyncOpenAI supports both legacy httpx.AsyncClient and httpx2 at runtime,
    # while its static stub annotates http_client as httpx2.AsyncClient | None.
    typed_http_client = cast(DefaultAsyncHttpxClient | None, http_client)
    return AsyncOpenAI(
        api_key=settings.openai_api_key.get_secret_value(),
        base_url=settings.openai_base_url,
        timeout=settings.llm_timeout_seconds,
        max_retries=settings.llm_max_retries,
        http_client=typed_http_client,
    )
