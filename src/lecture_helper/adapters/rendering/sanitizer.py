"""nh3 sanitizer policy (Phase 3): strict allowlist for LLM-generated HTML.

Implements the :class:`~lecture_helper.domain.interfaces.HTMLSanitizer`
protocol. The policy keeps semantic HTML, document structure, directive
classes/ids, ``data-*`` localization and widget attributes, table semantics and
inline SVG primitives (with geometry/presentation attributes), while stripping:

* ``script``/``style``/``iframe``/``img`` elements and any ``src`` attribute
  (zero external resources, no SSRF surface for WeasyPrint);
* every ``on*`` event-handler attribute (nothing in the allowlist matches);
* ``style`` attributes and ``url()`` payloads;
* ``href``/``xlink:href`` values outside ``http``/``https``/``mailto``
  (kills ``javascript:`` and friends); ``xlink:href`` is not allowlisted at all.

Relative URLs (``#anchor`` TOC links, ``/local`` paths) pass through untouched.
"""

from __future__ import annotations

from typing import Final

import nh3

#: Semantic HTML plus the document-structure tags the templates rely on.
_SEMANTIC_TAGS: Final[frozenset[str]] = frozenset(
    {
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "p",
        "div",
        "span",
        "strong",
        "b",
        "em",
        "i",
        "u",
        "s",
        "del",
        "ins",
        "mark",
        "small",
        "sub",
        "sup",
        "br",
        "hr",
        "blockquote",
        "pre",
        "code",
        "q",
        "cite",
        "abbr",
        "time",
        "var",
        "kbd",
        "samp",
        "ul",
        "ol",
        "li",
        "dl",
        "dt",
        "dd",
        "a",
        "figure",
        "figcaption",
        "table",
        "thead",
        "tbody",
        "tfoot",
        "tr",
        "th",
        "td",
        "caption",
        "colgroup",
        "col",
        "section",
        "header",
        "footer",
        "main",
        "article",
        "aside",
        "nav",
    }
)

#: Inline SVG primitives from the caption-contract diagram vocabulary.
#: ``linearGradient`` keeps its camelCase spelling: the HTML parser applies the
#: spec's SVG case fixups, so both ``linearGradient`` and ``lineargradient``
#: arrive here as ``linearGradient``.
_SVG_TAGS: Final[frozenset[str]] = frozenset(
    {
        "svg",
        "g",
        "path",
        "rect",
        "circle",
        "line",
        "polyline",
        "polygon",
        "text",
        "tspan",
        "defs",
        "title",
        "desc",
        "marker",
        "linearGradient",
        "stop",
    }
)

_ALLOWED_TAGS: Final[frozenset[str]] = _SEMANTIC_TAGS | _SVG_TAGS

_SVG_ROOT_ATTRS: Final[frozenset[str]] = frozenset(
    {
        "viewBox",
        "width",
        "height",
        "xmlns",
        "preserveAspectRatio",
        "fill",
        "stroke",
        "stroke-width",
        "opacity",
    }
)

_G_ATTRS: Final[frozenset[str]] = frozenset(
    {
        "fill",
        "stroke",
        "stroke-width",
        "opacity",
        "transform",
    }
)

_PATH_ATTRS: Final[frozenset[str]] = frozenset(
    {
        "d",
        "fill",
        "stroke",
        "stroke-width",
        "stroke-linecap",
        "stroke-linejoin",
        "fill-rule",
        "fill-opacity",
        "stroke-opacity",
        "transform",
        "opacity",
    }
)

_RECT_ATTRS: Final[frozenset[str]] = frozenset(
    {
        "x",
        "y",
        "width",
        "height",
        "rx",
        "ry",
        "fill",
        "stroke",
        "transform",
        "opacity",
    }
)

_CIRCLE_ATTRS: Final[frozenset[str]] = frozenset(
    {
        "cx",
        "cy",
        "r",
        "fill",
        "stroke",
        "transform",
        "opacity",
    }
)

_LINE_ATTRS: Final[frozenset[str]] = frozenset(
    {
        "x1",
        "y1",
        "x2",
        "y2",
        "stroke",
        "stroke-width",
        "transform",
        "opacity",
    }
)

_POINTS_ATTRS: Final[frozenset[str]] = frozenset(
    {
        "points",
        "fill",
        "stroke",
        "stroke-width",
        "transform",
        "opacity",
    }
)

_TEXT_ATTRS: Final[frozenset[str]] = frozenset(
    {
        "x",
        "y",
        "dx",
        "dy",
        "fill",
        "stroke",
        "font-size",
        "font-family",
        "font-weight",
        "text-anchor",
        "dominant-baseline",
        "transform",
        "opacity",
    }
)

_TSPAN_ATTRS: Final[frozenset[str]] = frozenset(
    {
        "x",
        "y",
        "dx",
        "dy",
        "fill",
        "stroke",
        "font-size",
        "transform",
    }
)

_MARKER_ATTRS: Final[frozenset[str]] = frozenset(
    {
        "markerWidth",
        "markerHeight",
        "refX",
        "refY",
        "orient",
        "markerUnits",
    }
)

_GRADIENT_ATTRS: Final[frozenset[str]] = frozenset(
    {
        "x1",
        "y1",
        "x2",
        "y2",
        "gradientUnits",
        "gradientTransform",
        "spreadMethod",
    }
)

_STOP_ATTRS: Final[frozenset[str]] = frozenset(
    {
        "offset",
        "stop-color",
        "stop-opacity",
    }
)

#: Per-tag attribute allowlist; ``"*"`` applies to every tag. Event handlers
#: (``on*``) and ``style`` are simply absent and get dropped.
_ALLOWED_ATTRIBUTES: Final[dict[str, frozenset[str]]] = {
    "*": frozenset({"class", "id"}),
    "a": frozenset({"href"}),
    "ol": frozenset({"start"}),
    "th": frozenset({"colspan", "rowspan", "scope"}),
    "td": frozenset({"colspan", "rowspan"}),
    "svg": _SVG_ROOT_ATTRS,
    "g": _G_ATTRS,
    "path": _PATH_ATTRS,
    "rect": _RECT_ATTRS,
    "circle": _CIRCLE_ATTRS,
    "line": _LINE_ATTRS,
    "polyline": _POINTS_ATTRS,
    "polygon": _POINTS_ATTRS,
    "text": _TEXT_ATTRS,
    "tspan": _TSPAN_ATTRS,
    "marker": _MARKER_ATTRS,
    "linearGradient": _GRADIENT_ATTRS,
    "stop": _STOP_ATTRS,
}

#: ``javascript:`` and other dangerous schemes never survive; relative URLs
#: (``#toc``, ``/path``) pass through via nh3's default relative handling.
_URL_SCHEMES: Final[frozenset[str]] = frozenset({"http", "https", "mailto"})

#: ``data-trans-*``, ``data-lang-primary/secondary``, ``data-widget`` ...
_GENERIC_PREFIXES: Final[frozenset[str]] = frozenset({"data"})


class Nh3HTMLSanitizer:
    """Applies the nh3 allowlist policy to generated HTML."""

    def __init__(self) -> None:
        self._cleaner = nh3.Cleaner(
            tags=_ALLOWED_TAGS,
            attributes=_ALLOWED_ATTRIBUTES,
            generic_attribute_prefixes=_GENERIC_PREFIXES,
            url_schemes=_URL_SCHEMES,
        )

    def sanitize(self, html: str) -> str:
        return self._cleaner.clean(html)
