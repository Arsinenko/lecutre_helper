"""Application-level API settings loaded from environment variables.

Kept separate from :class:`~lecture_helper.adapters.settings.OpenAISettings` (which
covers OpenAI client concerns): these are HTTP-layer configuration knobs. Every
field has a default, so constructing :class:`ApiSettings` never requires a populated
environment.

``MAX_UPLOAD_BYTES`` is read independently by both settings classes, which keeps the
API-layer upload ceiling (pre-read spool guard) and the Whisper adapter's
defence-in-depth bound in agreement (issue B1).
"""

from __future__ import annotations

from typing import Final

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_MAX_UPLOAD_BYTES: Final = 26_214_400
"""Mirrors ``OpenAISettings.DEFAULT_MAX_UPLOAD_BYTES`` (25 MiB)."""


class ApiSettings(BaseSettings):
    """Environment-driven settings for the HTTP API layer."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
    )

    max_upload_bytes: int = Field(default=DEFAULT_MAX_UPLOAD_BYTES, ge=1)
