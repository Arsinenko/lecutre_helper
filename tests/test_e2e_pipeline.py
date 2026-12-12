"""End-to-end pipeline and architectural boundary tests (Phase 7).

Exercises the full stack (FastAPI -> LectureProcessingService -> OpenAI adapters
with httpx.MockTransport -> MarkdownNoteParser -> JinjaHTMLRenderer ->
Nh3HTMLSanitizer -> WeasyPrintRenderer with fake PDFEngine) with zero network,
filesystem or native Cairo dependencies.
"""

from __future__ import annotations

import ast
from pathlib import Path

import httpx
from pydantic import SecretStr

from lecture_helper.adapters.generation.openai_notes import OpenAIChatNoteGenerator
from lecture_helper.adapters.rendering import (
    DispatchingDocumentRenderer,
    JinjaHTMLRenderer,
    Nh3HTMLSanitizer,
    WeasyPrintRenderer,
)
from lecture_helper.adapters.rendering.weasyprint_pdf import UrlFetcher, local_only_url_fetcher
from lecture_helper.adapters.settings import OpenAISettings, create_async_openai_client
from lecture_helper.adapters.transcription.openai_whisper import OpenAIWhisperTranscriber
from lecture_helper.api.app import create_app
from lecture_helper.api.deps import (
    get_document_renderer,
    get_note_generator,
    get_transcriber,
)
from lecture_helper.templates.registry import StaticTemplateRegistry

_E2E_CONTRACT_MD = """\
# Classical Mechanics

**Unit:** Unit 3
**Topic:** Newton's Laws

::: summary
| Law | Formula |
| --- | --- |
| Second | F = ma |

$$
F = m a
$$
:::

## Laws of Motion

<div data-lang-primary="en">Force equals mass times acceleration.</div>
<div data-lang-secondary="es">La fuerza es igual a la masa por la aceleración.</div>

::: key Core Principle
- Net force determines acceleration.
:::

::: example extra
Pushing an empty shopping cart accelerates faster than a full one.
:::

::: diagram "Free Body Diagram"
<svg viewBox="0 0 200 120" xmlns="http://www.w3.org/2000/svg">
  <rect x="70" y="40" width="60" height="40" fill="none" stroke="currentColor" />
  <line x1="130" y1="60" x2="180" y2="60" stroke="currentColor" />
</svg>
:::
"""

_TRANSCRIPT = (
    "In today's classical mechanics lecture we cover Newton's three laws of motion, "
    "inertial reference frames, free body diagrams, and how net force produces acceleration."
)


class _RecordingPDFEngine:
    def __init__(self) -> None:
        self.rendered_html: list[str] = []
        self.fetchers: list[UrlFetcher] = []

    def html_to_pdf(self, html: str, *, url_fetcher: UrlFetcher) -> bytes:
        self.rendered_html.append(html)
        self.fetchers.append(url_fetcher)
        return b"%PDF-1.7\n%e2e-generated\n"


def _make_mock_openai_settings() -> OpenAISettings:
    return OpenAISettings(
        openai_api_key=SecretStr("sk-test-e2e-key"),
        openai_base_url="https://mock.openai.local/v1",
        openai_chat_model="gpt-4o-test",
        openai_whisper_model="whisper-test",
    )


def _mock_openai_handler(request: httpx.Request) -> httpx.Response:
    if request.url.path.endswith("/audio/transcriptions"):
        return httpx.Response(200, json={"text": _TRANSCRIPT})
    if request.url.path.endswith("/chat/completions"):
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-e2e",
                "object": "chat.completion",
                "created": 1700000000,
                "model": "gpt-4o-test",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": _E2E_CONTRACT_MD},
                        "finish_reason": "stop",
                    }
                ],
            },
        )
    return httpx.Response(404, json={"error": {"message": "unexpected path"}})


async def test_e2e_audio_bytes_to_pdf_bytes_through_all_layers() -> None:
    settings = _make_mock_openai_settings()
    http_client = httpx.AsyncClient(transport=httpx.MockTransport(_mock_openai_handler))
    openai_client = create_async_openai_client(settings, http_client=http_client)

    pdf_engine = _RecordingPDFEngine()
    registry = StaticTemplateRegistry()
    html_renderer = JinjaHTMLRenderer(registry=registry, sanitizer=Nh3HTMLSanitizer())
    pdf_renderer = WeasyPrintRenderer(html_renderer=html_renderer, pdf_engine=pdf_engine)
    dispatcher = DispatchingDocumentRenderer(html_renderer=html_renderer, pdf_renderer=pdf_renderer)

    app = create_app()
    app.dependency_overrides[get_transcriber] = lambda: OpenAIWhisperTranscriber(
        settings, client=openai_client
    )
    app.dependency_overrides[get_note_generator] = lambda: OpenAIChatNoteGenerator(
        settings, client=openai_client
    )
    app.dependency_overrides[get_document_renderer] = lambda: dispatcher

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            resp = await client.post(
                "/notes",
                files={"file": ("mechanics_03.mp3", b"ID3fake-mp3-payload", "audio/mpeg")},
                data={
                    "format": "pdf",
                    "template": "print",
                    "language": "en",
                    "bilingual": "en:es",
                    "diagrams_enabled": "true",
                    "subject": "Physics",
                },
            )
    finally:
        await http_client.aclose()

    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/pdf"
    assert resp.headers["content-disposition"] == (
        'attachment; filename="classical-mechanics-unit-3.pdf"'
    )
    assert resp.content.startswith(b"%PDF-1.7")
    assert len(pdf_engine.rendered_html) == 1
    assert pdf_engine.fetchers == [local_only_url_fetcher]

    html_sent_to_pdf = pdf_engine.rendered_html[0]
    assert "Classical Mechanics" in html_sent_to_pdf
    assert "@media print" in html_sent_to_pdf
    assert "<svg " in html_sent_to_pdf
    assert "<figcaption>Free Body Diagram</figcaption>" in html_sent_to_pdf
    assert 'data-lang-primary="en"' in html_sent_to_pdf
    assert 'data-lang-secondary="es"' in html_sent_to_pdf


async def test_e2e_text_to_html_strips_diagrams_when_disabled() -> None:
    settings = _make_mock_openai_settings()
    # Return markdown without diagrams when diagrams_enabled=False (contract-compliant)
    # and verify full interactive HTML output.
    no_diagram_md = _E2E_CONTRACT_MD.split("::: diagram", maxsplit=1)[0].rstrip() + "\n"

    def _chat_only(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-e2e-html",
                "object": "chat.completion",
                "created": 1700000000,
                "model": "gpt-4o-test",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": no_diagram_md},
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(_chat_only))
    openai_client = create_async_openai_client(settings, http_client=http_client)

    app = create_app()
    app.dependency_overrides[get_transcriber] = lambda: OpenAIWhisperTranscriber(
        settings, client=openai_client
    )
    app.dependency_overrides[get_note_generator] = lambda: OpenAIChatNoteGenerator(
        settings, client=openai_client
    )

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            resp = await client.post(
                "/notes",
                data={
                    "text": _TRANSCRIPT,
                    "format": "html",
                    "template": "default",
                    "bilingual": "en:es",
                    "diagrams_enabled": "false",
                },
            )
    finally:
        await http_client.aclose()

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    assert "<script src=" not in resp.text
    assert "<svg " not in resp.text
    assert 'data-bilingual-view="parallel"' in resp.text
    assert "Solo lo esencial" in resp.text


def test_core_services_import_only_domain_and_stdlib() -> None:
    """Enforce Clean Architecture: services/ must never import adapters or concrete libs."""
    services_dir = Path(__file__).resolve().parents[1] / "src" / "lecture_helper" / "services"
    forbidden_prefixes = (
        "lecture_helper.adapters",
        "lecture_helper.api",
        "lecture_helper.templates",
        "fastapi",
        "openai",
        "weasyprint",
        "nh3",
        "jinja2",
        "markdown_it",
        "mdit_py_plugins",
    )

    for py_file in sorted(services_dir.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(forbidden_prefixes), (
                        f"{py_file.name} imports forbidden module {alias.name!r}"
                    )
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith(forbidden_prefixes), (
                    f"{py_file.name} imports from forbidden module {node.module!r}"
                )
