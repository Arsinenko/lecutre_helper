"""markdown-it configuration for the contract directive dialect (Phase 3).

Single source of truth for turning contract Markdown into HTML:

* ``::: kind [args]`` containers (``mdit_py_plugins.container``) render as
  ``<div class="callout ...">`` for callouts and ``<figure>`` for tables and
  diagrams, with ``<figcaption>`` captions per the caption contract.
* ``$$ ... $$`` display math and ``\\(...\\)`` inline math become static,
  escaped spans — KaTeX-free, zero CDN.
* Heading anchors (``mdit_py_plugins.anchors``) share :func:`slugify_heading`
  with the parser so TOC ids and ``Section.anchor`` stay in sync.
* GFM tables enabled on top of the commonmark preset.

The Phase 3 parser (:mod:`lecture_helper.adapters.rendering.note_parser`)
consumes the very same token stream, so both sides agree on directive syntax.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import TYPE_CHECKING, Final

from markdown_it import MarkdownIt
from markdown_it.common.utils import escapeHtml
from mdit_py_plugins.anchors import anchors_plugin
from mdit_py_plugins.container import container_plugin

if TYPE_CHECKING:
    from markdown_it.rules_block import StateBlock
    from markdown_it.rules_inline import StateInline
    from markdown_it.token import Token
    from markdown_it.utils import EnvType, OptionsDict

#: Registered name of the directive container rule; token types are
#: ``container_<CONTAINER_NAME>_open`` / ``container_<CONTAINER_NAME>_close``.
CONTAINER_NAME: Final = "callout"

#: Directive kinds the contract defines; anything else degrades gracefully
#: (generic callout in HTML, generic paragraph block in the AST).
KNOWN_KINDS: Final[frozenset[str]] = frozenset(
    {"summary", "key", "warn", "example", "extra", "table", "diagram"}
)

_KIND_RE: Final = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")
_CAPTION_RE: Final = re.compile(r'"([^"]*)"')
_SLUG_STRIP_RE: Final = re.compile(r"[^a-z0-9._\s-]+")
_SLUG_SPACE_RE: Final = re.compile(r"\s+")

#: Kinds whose container renders as a ``<figure>`` carrying a caption.
_FIGURE_KINDS: Final[frozenset[str]] = frozenset({"table", "diagram"})


def slugify_heading(title: str) -> str:
    """Slug used for heading ids and ``Section.anchor`` (pattern ``[a-z0-9._-]*``)."""
    slug = _SLUG_SPACE_RE.sub("-", _SLUG_STRIP_RE.sub("", title.lower()).strip())
    return slug


def parse_directive_params(info: str) -> tuple[str, str]:
    """Split container ``info`` into ``(kind, args)``; kind is ``""`` when absent."""
    parts = info.strip().split(maxsplit=1)
    if not parts:
        return "", ""
    return parts[0], parts[1] if len(parts) > 1 else ""


def extract_caption(args: str) -> str:
    """Pull the first double-quoted caption out of directive args."""
    match = _CAPTION_RE.search(args)
    return match.group(1) if match else ""


def _validate_directive(params: str, markup: str) -> bool:
    kind, _ = parse_directive_params(params)
    return bool(_KIND_RE.fullmatch(kind))


def _container_classes(kind: str, args: str) -> str:
    if kind in _FIGURE_KINDS:
        return f"figure figure--{kind}"
    if kind not in KNOWN_KINDS:
        # Unknown directive: render a safe generic block instead of leaking
        # the arbitrary kind into the class list.
        return "callout generic"
    classes = ["callout", kind]
    if kind == "example" and "extra" in args.split():
        classes.append("extra")
    return " ".join(classes)


def _render_container(
    renderer: object,
    tokens: Sequence[Token],
    idx: int,
    options: OptionsDict,
    env: EnvType,
) -> str:
    token = tokens[idx]
    if token.nesting == 1:
        kind, args = parse_directive_params(token.info)
        tag = "figure" if kind in _FIGURE_KINDS else "div"
        return f'<{tag} class="{_container_classes(kind, args)}">'
    opener = _find_opener(tokens, idx)
    html = ""
    if opener is not None:
        kind, args = parse_directive_params(opener.info)
        caption = extract_caption(args)
        if caption:
            html += f"<figcaption>{escapeHtml(caption)}</figcaption>"
        tag = "figure" if kind in _FIGURE_KINDS else "div"
        html += f"</{tag}>"
    return html


def _find_opener(tokens: Sequence[Token], idx: int) -> Token | None:
    """Locate the container open token matching the close token at ``idx``."""
    depth = 0
    open_type = f"container_{CONTAINER_NAME}_open"
    close_type = f"container_{CONTAINER_NAME}_close"
    for j in range(idx - 1, -1, -1):
        token = tokens[j]
        if token.type == close_type:
            depth += 1
        elif token.type == open_type:
            if depth == 0:
                return token
            depth -= 1
    return None


def _formula_block_rule(state: StateBlock, start_line: int, end_line: int, silent: bool) -> bool:
    """Block rule for ``$$ ... $$`` display math (multi-line and single-line)."""
    src = state.src
    start = state.bMarks[start_line] + state.tShift[start_line]
    maximum = state.eMarks[start_line]
    if src[start : start + 2] != "$$":
        return False
    first_line = src[start:maximum]
    stripped = first_line.strip()
    if stripped.endswith("$$") and stripped != "$$":
        content = stripped[2:-2].strip()
        if not content:
            return False
        if not silent:
            _push_formula(state, content, start_line, start_line + 1)
        state.line = start_line + 1
        return True
    if stripped != "$$":
        return False
    for line in range(start_line + 1, end_line):
        b = state.bMarks[line] + state.tShift[line]
        e = state.eMarks[line]
        if src[b:e].strip() == "$$":
            parts = [
                src[state.bMarks[n] + state.tShift[n] : state.eMarks[n]]
                for n in range(start_line + 1, line)
            ]
            content = "\n".join(parts).strip()
            if not content:
                return False
            if not silent:
                _push_formula(state, content, start_line, line + 1)
            state.line = line + 1
            return True
    return False


def _push_formula(state: StateBlock, content: str, first_line: int, last_line: int) -> None:
    token = state.push("formula_block", "div", 0)
    token.block = True
    token.content = content
    token.markup = "$$"
    token.map = [first_line, last_line]


def _formula_inline_rule(state: StateInline, silent: bool) -> bool:
    """Inline rule for ``\\(...\\)`` math; runs before the escape rule."""
    pos = state.pos
    if not state.src.startswith("\\(", pos):
        return False
    end = state.src.find("\\)", pos + 2)
    if end == -1:
        return False
    content = state.src[pos + 2 : end]
    if not content.strip():
        return False
    if not silent:
        token = state.push("formula_inline", "span", 0)
        token.content = content
        token.markup = "\\("
    state.pos = end + 2
    return True


def _render_formula_block(
    renderer: object,
    tokens: Sequence[Token],
    idx: int,
    options: OptionsDict,
    env: EnvType,
) -> str:
    return f'<div class="formula formula--display">{escapeHtml(tokens[idx].content)}</div>'


def _render_formula_inline(
    renderer: object,
    tokens: Sequence[Token],
    idx: int,
    options: OptionsDict,
    env: EnvType,
) -> str:
    return f'<span class="formula formula--inline">{escapeHtml(tokens[idx].content)}</span>'


def build_dialect_markdown() -> MarkdownIt:
    """Assemble the shared MarkdownIt instance for the contract dialect."""
    md = MarkdownIt("commonmark")
    md.enable("table")
    container_plugin(
        md,
        CONTAINER_NAME,
        validate=_validate_directive,
        render=_render_container,
    )
    md.block.ruler.before("fence", "formula_block", _formula_block_rule)
    md.inline.ruler.before("escape", "formula_inline", _formula_inline_rule)
    md.add_render_rule("formula_block", _render_formula_block)
    md.add_render_rule("formula_inline", _render_formula_inline)
    anchors_plugin(md, min_level=1, max_level=2, slug_func=slugify_heading)
    return md
