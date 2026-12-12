"""Async API tests using httpx.AsyncClient + ASGITransport (Phase 6, no uvicorn)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import BinaryIO

import httpx
import pytest

from lecture_helper.adapters.rendering import (
    DispatchingDocumentRenderer,
    JinjaHTMLRenderer,
    Nh3HTMLSanitizer,
    WeasyPrintRenderer,
)
from lecture_helper.adapters.rendering.weasyprint_pdf import UrlFetcher
from lecture_helper.api.app import create_app
from lecture_helper.api.deps import (
    get_api_settings,
    get_audio_validator,
    get_document_renderer,
    get_note_generator,
    get_openai_settings,
    get_transcriber,
)
from lecture_helper.domain.errors import (
    GenerationFailedError,
    RenderingFailedError,
    TranscriptionFailedError,
)
from lecture_helper.domain.models import GenerationOptions
from lecture_helper.services.audio_validator import AudioValidator
from lecture_helper.templates.registry import StaticTemplateRegistry

VALID_CONTRACT_MARKDOWN = """\
# Microeconomics

**Unit:** Unit 2
**Topic:** Supply and Demand

::: summary
| Term | Meaning |
| --- | --- |
| P | Price |

$$
Q_d = a - bP
$$
:::

## Market Equilibrium

Equilibrium occurs where quantity demanded equals quantity supplied.

::: key Core Rule
- Price adjusts until excess demand is zero.
:::

::: example extra
A coffee shop raises prices on a rainy morning.
:::
"""

LONG_TRANSCRIPT = (
    "Today we study market equilibrium, supply and demand curves, and how prices adjust "
    "to clear excess demand or excess supply in competitive markets."
)


@pytest.fixture(autouse=True)
def _clear_settings_caches() -> Iterator[None]:
    """Keep env-driven settings caches from leaking state between tests."""
    get_api_settings.cache_clear()
    get_openai_settings.cache_clear()
    yield
    get_api_settings.cache_clear()
    get_openai_settings.cache_clear()


class FakeTranscriber:
    def __init__(self, *, text: str = LONG_TRANSCRIPT, error: Exception | None = None) -> None:
        self.text = text
        self.error = error
        self.seen_filenames: list[str] = []

    async def transcribe(self, audio_source: BinaryIO, *, filename: str) -> str:
        self.seen_filenames.append(filename)
        _ = audio_source.read()
        if self.error is not None:
            raise self.error
        return self.text


class FakeNoteGenerator:
    def __init__(
        self,
        *,
        markdown: str = VALID_CONTRACT_MARKDOWN,
        error: Exception | None = None,
    ) -> None:
        self.markdown = markdown
        self.error = error
        self.seen_options: list[GenerationOptions] = []

    async def generate_markdown(self, transcript: str, options: GenerationOptions) -> str:
        self.seen_options.append(options)
        if self.error is not None:
            raise self.error
        return self.markdown


class FakePDFEngine:
    def __init__(self, *, payload: bytes = b"%PDF-1.7\nlecture\n", fail: bool = False) -> None:
        self.payload = payload
        self.fail = fail
        self.calls = 0

    def html_to_pdf(self, html: str, *, url_fetcher: UrlFetcher) -> bytes:
        self.calls += 1
        if self.fail:
            raise RenderingFailedError("pdf engine failed")
        return self.payload


def _build_test_app(
    *,
    transcriber: FakeTranscriber | None = None,
    generator: FakeNoteGenerator | None = None,
    pdf_engine: FakePDFEngine | None = None,
    validator: AudioValidator | None = None,
) -> tuple[object, FakeTranscriber, FakeNoteGenerator, FakePDFEngine]:
    app = create_app()
    fake_transcriber = transcriber or FakeTranscriber()
    fake_generator = generator or FakeNoteGenerator()
    fake_pdf_engine = pdf_engine or FakePDFEngine()

    registry = StaticTemplateRegistry()
    html_renderer = JinjaHTMLRenderer(registry=registry, sanitizer=Nh3HTMLSanitizer())
    pdf_renderer = WeasyPrintRenderer(html_renderer=html_renderer, pdf_engine=fake_pdf_engine)
    dispatcher = DispatchingDocumentRenderer(html_renderer=html_renderer, pdf_renderer=pdf_renderer)

    app.dependency_overrides[get_transcriber] = lambda: fake_transcriber
    app.dependency_overrides[get_note_generator] = lambda: fake_generator
    app.dependency_overrides[get_document_renderer] = lambda: dispatcher
    if validator is not None:
        app.dependency_overrides[get_audio_validator] = lambda: validator
    return app, fake_transcriber, fake_generator, fake_pdf_engine


async def test_healthz_returns_ok() -> None:
    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


async def test_readyz_and_notes_report_configuration_error_without_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Issue B5: missing/blank credentials become 503 configuration_error, not an opaque 500."""
    monkeypatch.setenv("OPENAI_API_KEY", "")
    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        readyz = await client.get("/readyz")
        notes = await client.post("/notes", data={"text": LONG_TRANSCRIPT})

    assert readyz.status_code == 503
    assert readyz.json()["code"] == "configuration_error"
    assert notes.status_code == 503
    assert notes.json()["code"] == "configuration_error"


async def test_readyz_ok_when_api_key_is_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-key")
    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/readyz")

    assert resp.status_code == 200
    assert resp.json() == {"status": "ready"}


async def test_scalar_docs_returns_html_referencing_openapi() -> None:
    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/scalar")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    assert "/openapi.json" in resp.text
    assert "Lecture Helper API" in resp.text


async def test_text_to_html_returns_200_with_disposition_and_interactive_html() -> None:
    app, _, generator, _ = _build_test_app()
    transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/notes",
            data={
                "text": LONG_TRANSCRIPT,
                "template": "default",
                "format": "html",
                "language": "en",
                "subject": "Economics",
            },
        )

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    assert resp.headers["content-disposition"] == (
        'attachment; filename="microeconomics-unit-2.html"'
    )
    body = resp.text
    assert "<!DOCTYPE html>" in body
    assert "<style>" in body
    assert "<script>" in body
    assert "Solo lo esencial" in body
    assert "Microeconomics" in body
    assert generator.seen_options[0].domain_subject == "Economics"


async def test_audio_to_pdf_returns_200_with_fake_transcriber() -> None:
    app, transcriber, _, pdf_engine = _build_test_app()
    transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/notes",
            files={"file": ("lecture01.mp3", b"ID3fake-audio-bytes", "audio/mpeg")},
            data={"format": "pdf", "template": "print"},
        )

    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/pdf"
    assert resp.headers["content-disposition"] == (
        'attachment; filename="microeconomics-unit-2.pdf"'
    )
    assert resp.content == b"%PDF-1.7\nlecture\n"
    assert transcriber.seen_filenames == ["lecture01.mp3"]
    assert pdf_engine.calls == 1


async def test_unsupported_mime_returns_415() -> None:
    app, transcriber, _, _ = _build_test_app()
    transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/notes",
            files={"file": ("notes.mp3", b"fake-bytes", "application/pdf")},
        )

    assert resp.status_code == 415
    assert resp.json()["code"] == "audio_unsupported_mime"
    assert transcriber.seen_filenames == []


async def test_oversize_audio_returns_413() -> None:
    app, transcriber, _, _ = _build_test_app(validator=AudioValidator(max_bytes=64))
    transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/notes",
            files={"file": ("big.mp3", b"x" * 128, "audio/mpeg")},
        )

    assert resp.status_code == 413
    assert resp.json()["code"] == "audio_too_large"
    assert transcriber.seen_filenames == []


async def test_max_upload_bytes_env_caps_api_upload(monkeypatch: pytest.MonkeyPatch) -> None:
    """Issue B1: ``MAX_UPLOAD_BYTES`` must bound the API-layer upload, not just Whisper."""
    monkeypatch.setenv("MAX_UPLOAD_BYTES", "64")
    app, transcriber, _, _ = _build_test_app()
    transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/notes",
            files={"file": ("big.mp3", b"x" * 128, "audio/mpeg")},
        )

    assert resp.status_code == 413
    body = resp.json()
    assert body["code"] == "audio_too_large"
    assert "64" in body["detail"]
    assert transcriber.seen_filenames == []


@pytest.mark.parametrize("bad_template", ["unknown", "../../etc/passwd"])
async def test_unknown_or_traversal_template_returns_422(bad_template: str) -> None:
    app, _, _, _ = _build_test_app()
    transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/notes",
            data={"text": LONG_TRANSCRIPT, "template": bad_template},
        )

    assert resp.status_code == 422
    assert resp.json()["code"] == "template_not_allowed"


async def test_upstream_generation_and_transcription_failures_return_502() -> None:
    app_gen, _, _, _ = _build_test_app(
        generator=FakeNoteGenerator(
            error=GenerationFailedError("upstream timeout", code="generation_timeout")
        )
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_gen),  # type: ignore[arg-type]
        base_url="http://test",
    ) as client:
        resp_gen = await client.post("/notes", data={"text": LONG_TRANSCRIPT})
    assert resp_gen.status_code == 502
    assert resp_gen.json()["code"] == "generation_timeout"

    app_tx, _, _, _ = _build_test_app(
        transcriber=FakeTranscriber(
            error=TranscriptionFailedError("whisper 503", code="transcription_upstream_error")
        )
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_tx),  # type: ignore[arg-type]
        base_url="http://test",
    ) as client:
        resp_tx = await client.post(
            "/notes",
            files={"file": ("clip.wav", b"RIFFdata", "audio/wav")},
        )
    assert resp_tx.status_code == 502
    assert resp_tx.json()["code"] == "transcription_upstream_error"


async def test_rendering_failure_returns_500() -> None:
    app, _, _, _ = _build_test_app(pdf_engine=FakePDFEngine(fail=True))
    transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/notes",
            data={"text": LONG_TRANSCRIPT, "format": "pdf"},
        )

    assert resp.status_code == 500
    assert resp.json()["code"] == "rendering_failed"


async def test_missing_or_both_inputs_and_short_transcript_return_400() -> None:
    app, _, _, _ = _build_test_app()
    transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp_empty = await client.post("/notes", data={"language": "en"})
        resp_both = await client.post(
            "/notes",
            files={"file": ("a.mp3", b"abc", "audio/mpeg")},
            data={"text": LONG_TRANSCRIPT},
        )
        resp_short = await client.post("/notes", data={"text": "too short"})

    assert resp_empty.status_code == 400
    assert resp_empty.json()["code"] == "invalid_source"
    assert resp_both.status_code == 400
    assert resp_both.json()["code"] == "invalid_source"
    assert resp_short.status_code == 400
    assert resp_short.json()["code"] == "empty_transcript"


async def test_bilingual_shorthand_and_invalid_options() -> None:
    bilingual_md = (
        VALID_CONTRACT_MARKDOWN
        + '\n<div data-lang-primary="es">Oferta</div>'
        + '<div data-lang-secondary="en">Supply</div>\n'
    )
    app, _, generator, _ = _build_test_app(generator=FakeNoteGenerator(markdown=bilingual_md))
    transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        ok = await client.post(
            "/notes",
            data={"text": LONG_TRANSCRIPT, "bilingual": "es:en"},
        )
        bad_bi = await client.post(
            "/notes",
            data={"text": LONG_TRANSCRIPT, "bilingual": "es:es"},
        )
        bad_lang = await client.post(
            "/notes",
            data={"text": LONG_TRANSCRIPT, "language": "INVALID_LANG"},
        )
        bad_json = await client.post(
            "/notes",
            data={"text": LONG_TRANSCRIPT, "bilingual": "{not-json"},
        )

    assert ok.status_code == 200
    assert generator.seen_options[0].bilingual is not None
    assert generator.seen_options[0].bilingual.primary_language == "es"
    assert generator.seen_options[0].bilingual.secondary_language == "en"
    assert bad_bi.status_code == 422
    assert bad_bi.json()["code"] == "bilingual_invalid"
    assert bad_lang.status_code == 422
    assert bad_lang.json()["code"] == "options_validation"
    assert bad_json.status_code == 422
    assert bad_json.json()["code"] == "bilingual_invalid"


async def test_invalid_form_field_returns_request_validation_envelope() -> None:
    """Issue B2: FastAPI request-validation failures use the standard {detail, code} envelope."""
    app, _, _, _ = _build_test_app()
    transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        bad_format = await client.post("/notes", data={"text": LONG_TRANSCRIPT, "format": "docx"})
        bad_ratio = await client.post(
            "/notes", data={"text": LONG_TRANSCRIPT, "essentials_ratio": "abc"}
        )

    for resp in (bad_format, bad_ratio):
        assert resp.status_code == 422
        body = resp.json()
        assert body["code"] == "request_validation"
        assert isinstance(body["detail"], str)
        assert body["detail"]


async def test_unknown_path_returns_404_with_standard_envelope() -> None:
    """Issue B2: plain HTTP exceptions (404/405) are normalised into the envelope too."""
    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/does-not-exist")

    assert resp.status_code == 404
    body = resp.json()
    assert body["code"] == "http_error_404"
    assert isinstance(body["detail"], str)
