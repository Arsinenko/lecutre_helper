"""Rendering adapters: markdown-it dialect, sanitizer, Jinja HTML, WeasyPrint PDF."""

from lecture_helper.adapters.rendering.dispatcher import DispatchingDocumentRenderer
from lecture_helper.adapters.rendering.html_renderer import (
    DEFAULT_THEME,
    THEMES,
    JinjaHTMLRenderer,
    TocItem,
)
from lecture_helper.adapters.rendering.markdown_dialect import (
    CONTAINER_NAME,
    KNOWN_KINDS,
    build_dialect_markdown,
    slugify_heading,
)
from lecture_helper.adapters.rendering.note_parser import MarkdownNoteParser
from lecture_helper.adapters.rendering.sanitizer import Nh3HTMLSanitizer
from lecture_helper.adapters.rendering.weasyprint_pdf import (
    PDFEngine,
    WeasyPrintPDFEngine,
    WeasyPrintRenderer,
    local_only_url_fetcher,
)

__all__ = [
    "CONTAINER_NAME",
    "DEFAULT_THEME",
    "KNOWN_KINDS",
    "THEMES",
    "DispatchingDocumentRenderer",
    "JinjaHTMLRenderer",
    "MarkdownNoteParser",
    "Nh3HTMLSanitizer",
    "PDFEngine",
    "TocItem",
    "WeasyPrintPDFEngine",
    "WeasyPrintRenderer",
    "build_dialect_markdown",
    "local_only_url_fetcher",
    "slugify_heading",
]
