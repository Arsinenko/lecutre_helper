"""Unit tests for WeasyPrintRenderer, SSRF guard, and format dispatcher (Phase 5.2)."""

from __future__ import annotations

import pytest

from lecture_helper.adapters.rendering.dispatcher import DispatchingDocumentRenderer
from lecture_helper.adapters.rendering.html_renderer import JinjaHTMLRenderer
from lecture_helper.adapters.rendering.weasyprint_pdf import (
    PDFEngine,
    UrlFetcher,
    WeasyPrintRenderer,
    local_only_url_fetcher,
)
from lecture_helper.domain.errors import RenderingFailedError, TemplateNotAllowedError
from lecture_helper.domain.interfaces import DocumentRenderer
from lecture_helper.domain.models import OutputFormat

SAMPLE_MD = """\
# Thermodynamics

**Unit:** Unit 1
**Topic:** First Law

## Energy Conservation

$$
\\Delta U = Q - W
$$
"""


class FakePDFEngine:
    """In-memory fake PDFEngine capturing the rendered HTML and URL fetcher."""

    def __init__(self, *, payload: bytes = b"%PDF-1.7\nfake\n", fail: bool = False) -> None:
        self.payload = payload
        self.fail = fail
        self.seen_html: list[str] = []
        self.seen_fetchers: list[UrlFetcher] = []

    def html_to_pdf(self, html: str, *, url_fetcher: UrlFetcher) -> bytes:
        self.seen_html.append(html)
        self.seen_fetchers.append(url_fetcher)
        if self.fail:
            raise RuntimeError("cairo backend boom")
        return self.payload


def test_pdf_and_dispatching_renderers_conform_to_protocols() -> None:
    engine = FakePDFEngine()
    pdf_renderer = WeasyPrintRenderer(pdf_engine=engine)
    dispatcher = DispatchingDocumentRenderer(pdf_renderer=pdf_renderer)
    assert isinstance(engine, PDFEngine)
    assert isinstance(pdf_renderer, DocumentRenderer)
    assert isinstance(dispatcher, DocumentRenderer)


def test_pdf_renderer_reuses_html_and_print_css_with_ssrf_guard() -> None:
    engine = FakePDFEngine(payload=b"%PDF-1.7\nok\n")
    renderer = WeasyPrintRenderer(html_renderer=JinjaHTMLRenderer(), pdf_engine=engine)

    pdf = renderer.render(SAMPLE_MD, "default", OutputFormat.pdf)

    assert pdf == b"%PDF-1.7\nok\n"
    assert len(engine.seen_html) == 1
    assert "@media print" in engine.seen_html[0]
    assert "break-inside: avoid" in engine.seen_html[0]
    assert "Thermodynamics" in engine.seen_html[0]
    assert engine.seen_fetchers == [local_only_url_fetcher]


@pytest.mark.parametrize(
    "url",
    [
        "http://169.254.169.254/latest/meta-data/",
        "https://cdn.example.com/font.woff2",
        "file:///etc/passwd",
        "ftp://internal.corp/secret",
    ],
)
def test_local_only_url_fetcher_blocks_all_external_resources(url: str) -> None:
    with pytest.raises(RenderingFailedError) as exc_info:
        local_only_url_fetcher(url)
    assert exc_info.value.code == "remote_resource_blocked"


def test_pdf_renderer_rejects_path_traversal_before_invoking_engine() -> None:
    engine = FakePDFEngine()
    renderer = WeasyPrintRenderer(pdf_engine=engine)

    with pytest.raises(TemplateNotAllowedError):
        renderer.render(SAMPLE_MD, "../../etc/passwd", OutputFormat.pdf)
    assert engine.seen_html == []


def test_pdf_renderer_rejects_html_format_and_wraps_engine_errors() -> None:
    renderer = WeasyPrintRenderer(pdf_engine=FakePDFEngine())
    with pytest.raises(RenderingFailedError) as exc_info:
        renderer.render(SAMPLE_MD, "default", OutputFormat.html)
    assert exc_info.value.code == "unsupported_output_format"

    failing = WeasyPrintRenderer(pdf_engine=FakePDFEngine(fail=True))
    with pytest.raises(RenderingFailedError) as fail_info:
        failing.render(SAMPLE_MD, "default", OutputFormat.pdf)
    assert fail_info.value.code == "rendering_failed"


def test_dispatching_renderer_routes_by_output_format() -> None:
    engine = FakePDFEngine(payload=b"%PDF-1.7\ndispatched\n")
    html_renderer = JinjaHTMLRenderer()
    pdf_renderer = WeasyPrintRenderer(html_renderer=html_renderer, pdf_engine=engine)
    dispatcher = DispatchingDocumentRenderer(
        html_renderer=html_renderer,
        pdf_renderer=pdf_renderer,
    )

    html_bytes = dispatcher.render(SAMPLE_MD, "default", OutputFormat.html)
    pdf_bytes = dispatcher.render(SAMPLE_MD, "default", OutputFormat.pdf)

    assert b"<!DOCTYPE html>" in html_bytes
    assert pdf_bytes == b"%PDF-1.7\ndispatched\n"
    assert len(engine.seen_html) == 1
