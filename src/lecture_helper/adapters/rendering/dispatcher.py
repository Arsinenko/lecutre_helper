"""Format-dispatching :class:`DocumentRenderer` (Phase 5.2)."""

from __future__ import annotations

from lecture_helper.adapters.rendering.html_renderer import JinjaHTMLRenderer
from lecture_helper.adapters.rendering.weasyprint_pdf import WeasyPrintRenderer
from lecture_helper.domain.interfaces import DocumentRenderer
from lecture_helper.domain.models import OutputFormat


class DispatchingDocumentRenderer:
    """Dispatches ``render()`` to the HTML or PDF renderer by :class:`OutputFormat`."""

    def __init__(
        self,
        *,
        html_renderer: DocumentRenderer | None = None,
        pdf_renderer: DocumentRenderer | None = None,
    ) -> None:
        default_html = html_renderer or JinjaHTMLRenderer()
        self._html_renderer: DocumentRenderer = default_html
        if pdf_renderer is not None:
            self._pdf_renderer: DocumentRenderer = pdf_renderer
        elif isinstance(default_html, JinjaHTMLRenderer):
            self._pdf_renderer = WeasyPrintRenderer(html_renderer=default_html)
        else:
            self._pdf_renderer = WeasyPrintRenderer()

    def render(
        self,
        markdown_content: str,
        template_name: str,
        output_format: OutputFormat,
    ) -> bytes:
        """Route rendering to the matching format adapter."""
        if output_format is OutputFormat.html:
            return self._html_renderer.render(markdown_content, template_name, output_format)
        return self._pdf_renderer.render(markdown_content, template_name, output_format)
