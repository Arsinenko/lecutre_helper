"""Print-ready PDF renderer backed by WeasyPrint (Phase 5.2).

Implements :class:`~lecture_helper.domain.interfaces.DocumentRenderer` for
``OutputFormat.pdf``. Reuses :class:`JinjaHTMLRenderer` so the exact same
sanitized HTML and ``@media print`` stylesheet drive both browser printing and
PDF output.

SSRF protection: WeasyPrint is always invoked with :func:`local_only_url_fetcher`,
which refuses every external or filesystem URL fetch. Because our HTML is 100%
self-contained (inlined CSS + inline SVG), no network or local-file resolution
is ever needed.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable
from typing import Any, NoReturn, Protocol, runtime_checkable

from lecture_helper.adapters.rendering.html_renderer import JinjaHTMLRenderer
from lecture_helper.domain.errors import LectureHelperError, RenderingFailedError
from lecture_helper.domain.models import OutputFormat

UrlFetcher = Callable[[str], dict[str, object]]


def local_only_url_fetcher(url: str) -> NoReturn:
    """Reject all external and filesystem URL fetches to prevent WeasyPrint SSRF."""
    msg = f"external resource fetching is disabled during PDF rendering: {url!r}"
    raise RenderingFailedError(msg, code="remote_resource_blocked")


@runtime_checkable
class PDFEngine(Protocol):
    """Thin seam around WeasyPrint so unit tests can substitute a fake engine."""

    def html_to_pdf(self, html: str, *, url_fetcher: UrlFetcher) -> bytes: ...


class WeasyPrintPDFEngine:
    """Concrete :class:`PDFEngine` delegating to ``weasyprint.HTML``."""

    def html_to_pdf(self, html: str, *, url_fetcher: UrlFetcher) -> bytes:
        weasyprint = importlib.import_module("weasyprint")
        html_cls: Callable[..., Any] = weasyprint.HTML
        doc = html_cls(string=html, url_fetcher=url_fetcher)
        pdf_bytes: object = doc.write_pdf()
        if not isinstance(pdf_bytes, bytes):  # pragma: no cover - defensive guard
            msg = "WeasyPrint returned a non-bytes PDF payload"
            raise RenderingFailedError(msg)
        return pdf_bytes


class WeasyPrintRenderer:
    """Renders contract Markdown to PDF bytes via :class:`JinjaHTMLRenderer` + WeasyPrint."""

    def __init__(
        self,
        *,
        html_renderer: JinjaHTMLRenderer | None = None,
        pdf_engine: PDFEngine | None = None,
        url_fetcher: UrlFetcher = local_only_url_fetcher,
    ) -> None:
        self._html_renderer = html_renderer or JinjaHTMLRenderer()
        self._pdf_engine: PDFEngine = pdf_engine or WeasyPrintPDFEngine()
        self._url_fetcher = url_fetcher

    def render(
        self,
        markdown_content: str,
        template_name: str,
        output_format: OutputFormat,
    ) -> bytes:
        """Implement :class:`DocumentRenderer` for ``OutputFormat.pdf``."""
        if output_format is not OutputFormat.pdf:
            msg = f"WeasyPrintRenderer only supports pdf output, got {output_format.value!r}"
            raise RenderingFailedError(msg, code="unsupported_output_format")
        html = self._html_renderer.render_html(markdown_content, template_name)
        try:
            return self._pdf_engine.html_to_pdf(html, url_fetcher=self._url_fetcher)
        except LectureHelperError:
            raise
        except Exception as exc:
            msg = "PDF rendering failed"
            raise RenderingFailedError(msg) from exc
