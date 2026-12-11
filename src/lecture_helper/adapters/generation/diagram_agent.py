"""Optional diagram generation sub-agent and AST merge helpers (Phase 4)."""

from __future__ import annotations

import json
import re
from typing import Final, Protocol, runtime_checkable

from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionMessageParam

from lecture_helper.adapters.generation.openai_notes import request_chat_completion
from lecture_helper.adapters.settings import OpenAISettings, create_async_openai_client
from lecture_helper.domain.errors import GenerationFailedError
from lecture_helper.domain.interfaces import NoteGenerator, NoteParser
from lecture_helper.domain.models import DiagramBlock, GenerationOptions, NoteDocument
from lecture_helper.services.document_serialization import document_to_markdown

_DIAGRAM_MAX_TOKENS: Final = 2048
_OPEN_FENCE_RE: Final = re.compile(r"^```(?:svg|html|xml|json|markdown|md)?\s*$")
_SVG_RE: Final = re.compile(r"(?is)<svg\b[^>]*>.*?</svg>")
_FIGCAPTION_RE: Final = re.compile(r"(?is)<figcaption\b[^>]*>(.*?)</figcaption>")
_SVG_TITLE_RE: Final = re.compile(r"(?is)<title\b[^>]*>(.*?)</title>")
_VIEWBOX_RE: Final = re.compile(r"(?i)\bviewBox\s*=")
_UNSAFE_SVG_RE: Final = re.compile(
    r"(?i)<\s*(?:script|iframe|foreignObject)\b"
    r"|\bon[a-z]+\s*="
    r"|javascript\s*:"
    r"|\b(?:href|xlink:href|src)\s*=\s*[\"']?\s*(?:https?:|//)"
    r"|url\(\s*[\"']?\s*https?:",
)
_TOPIC_LINE_RE: Final = re.compile(r"(?m)^\*\*Topic:\*\*\s*(.+)$")
_H1_LINE_RE: Final = re.compile(r"(?m)^#\s+(.+)$")


@runtime_checkable
class DiagramGenerator(Protocol):
    """Sub-agent protocol producing a single inline SVG diagram and caption."""

    async def generate_diagram(
        self,
        concept: str,
        *,
        context: str = "",
        language: str = "en",
        domain_subject: str | None = None,
    ) -> DiagramBlock: ...


def build_diagram_system_prompt(
    *,
    language: str = "en",
    domain_subject: str | None = None,
) -> str:
    """Build the system prompt instructing the model to emit only ``<svg>`` + caption."""
    subject_note = (
        f"- Academic subject: {domain_subject}."
        if domain_subject
        else "- Academic subject: match the lecture concept."
    )
    return "\n".join(
        [
            "You are a technical diagram illustrator for academic study notes.",
            "Output ONLY one inline `<svg>` element and one `<figcaption>` element — no prose, "
            "no markdown headings, no code fences.",
            "",
            "## Diagram Contract",
            '- `<svg>` MUST declare a `viewBox` (for example `viewBox="0 0 600 320"`).',
            "- Use clean geometric primitives (`g`, `path`, `rect`, `circle`, `line`, `polyline`, "
            "`polygon`, `text`, `tspan`, `defs`, `marker`, `title`, `desc`).",
            "- Style strokes and fills with CSS theme variables (`var(--text)`, `var(--accent)`, "
            "`var(--muted)`, `var(--border)`, `var(--surface)`) so all HTML/print themes work.",
            f"- Write all labels and `<figcaption>` in language `{language}`.",
            subject_note,
            "- NEVER include `<script>`, `<iframe>`, `<foreignObject>`, inline `on*` event "
            "handlers, `javascript:` URLs, or external `http(s)://` URLs.",
        ]
    )


def _strip_outer_fence(raw_output: str) -> str:
    cleaned = raw_output.replace("\r\n", "\n").replace("\r", "\n").strip()
    lines = cleaned.split("\n")
    if len(lines) >= 2 and _OPEN_FENCE_RE.match(lines[0].strip()) and lines[-1].strip() == "```":
        return "\n".join(lines[1:-1]).strip()
    return cleaned


def _extract_svg_and_caption(raw_output: str) -> tuple[str | None, str]:
    cleaned = _strip_outer_fence(raw_output)
    if cleaned.startswith("{") and cleaned.endswith("}"):
        try:
            parsed: object = json.loads(cleaned)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, dict):
            svg_val = parsed.get("svg")
            caption_val = parsed.get("caption")
            if isinstance(svg_val, str):
                svg_match = _SVG_RE.search(svg_val)
                caption = caption_val.strip() if isinstance(caption_val, str) else ""
                return (svg_match.group(0).strip() if svg_match else None), caption

    svg_match = _SVG_RE.search(cleaned)
    svg = svg_match.group(0).strip() if svg_match else None

    caption_match = _FIGCAPTION_RE.search(cleaned)
    if caption_match is not None:
        caption = re.sub(r"<[^>]+>", "", caption_match.group(1)).strip()
    elif svg is not None:
        title_match = _SVG_TITLE_RE.search(svg)
        caption = title_match.group(1).strip() if title_match is not None else ""
    else:
        caption = ""
    return svg, caption


def validate_diagram_payload(svg: str | None, caption: str) -> list[str]:
    """Validate extracted SVG + caption against the diagram contract."""
    violations: list[str] = []
    if svg is None:
        return ["output does not contain a complete <svg>...</svg> element"]
    if not _VIEWBOX_RE.search(svg):
        violations.append("<svg> element is missing a viewBox attribute")
    if _UNSAFE_SVG_RE.search(svg):
        violations.append(
            "<svg> contains forbidden active content (<script>, on* handler, or external URL)"
        )
    if not caption.strip():
        violations.append("missing descriptive <figcaption> for diagram")
    return violations


def merge_diagram_into_document(
    document: NoteDocument,
    diagram: DiagramBlock,
    *,
    section_anchor: str | None = None,
    section_index: int = 0,
) -> NoteDocument:
    """Return a deep copy of ``document`` with ``diagram`` appended to a target section."""
    updated = document.model_copy(deep=True)
    if not updated.sections:
        msg = "cannot merge diagram into a document with no sections"
        raise GenerationFailedError(msg, code="diagram_merge_failed")

    if section_anchor is not None:
        for section in updated.sections:
            if section.anchor == section_anchor:
                section.blocks.append(diagram.model_copy(deep=True))
                return updated
        msg = f"target section anchor {section_anchor!r} was not found in document"
        raise GenerationFailedError(msg, code="diagram_merge_failed")

    if section_index < 0 or section_index >= len(updated.sections):
        msg = f"section_index {section_index} is out of range for {len(updated.sections)} sections"
        raise GenerationFailedError(msg, code="diagram_merge_failed")

    updated.sections[section_index].blocks.append(diagram.model_copy(deep=True))
    return updated


class OpenAIDiagramAgent:
    """Optional OpenAI-backed sub-agent generating a single inline ``<svg>`` + caption."""

    def __init__(
        self,
        settings: OpenAISettings,
        *,
        client: AsyncOpenAI | None = None,
    ) -> None:
        self._settings = settings
        self._client = client or create_async_openai_client(settings)

    async def generate_diagram(
        self,
        concept: str,
        *,
        context: str = "",
        language: str = "en",
        domain_subject: str | None = None,
    ) -> DiagramBlock:
        """Generate a validated :class:`DiagramBlock` with one deterministic repair pass."""
        if not concept.strip():
            msg = "diagram concept must not be empty"
            raise GenerationFailedError(msg, code="diagram_empty_concept")

        system_prompt = build_diagram_system_prompt(
            language=language,
            domain_subject=domain_subject,
        )
        user_content = f"Concept to illustrate: {concept.strip()}"
        if context.strip():
            user_content += f"\n\nLecture context:\n{context.strip()[:2000]}"

        messages: list[ChatCompletionMessageParam] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ]
        max_tokens = min(self._settings.llm_max_tokens, _DIAGRAM_MAX_TOKENS)

        raw_first = await request_chat_completion(
            self._client,
            model=self._settings.diagram_model,
            messages=messages,
            temperature=self._settings.llm_temperature,
            max_tokens=max_tokens,
        )
        svg, caption = _extract_svg_and_caption(raw_first)
        violations = validate_diagram_payload(svg, caption)
        if not violations and svg is not None:
            return DiagramBlock(svg=svg, caption=caption)

        bullet_list = "\n".join(f"- {item}" for item in violations)
        repair_messages: list[ChatCompletionMessageParam] = [
            *messages,
            {"role": "assistant", "content": raw_first},
            {
                "role": "user",
                "content": (
                    "Your diagram response violated the contract:\n"
                    f"{bullet_list}\n\n"
                    'Return ONLY a corrected `<svg viewBox="...">...</svg>` and '
                    "`<figcaption>...</figcaption>`."
                ),
            },
        ]
        raw_repaired = await request_chat_completion(
            self._client,
            model=self._settings.diagram_model,
            messages=repair_messages,
            temperature=0.0,
            max_tokens=max_tokens,
        )
        svg, caption = _extract_svg_and_caption(raw_repaired)
        remaining = validate_diagram_payload(svg, caption)
        if remaining or svg is None:
            details = "; ".join(remaining)
            msg = f"diagram output violated contract after repair: {details}"
            raise GenerationFailedError(msg, code="diagram_contract_violation")
        return DiagramBlock(svg=svg, caption=caption)


def _infer_diagram_concept(markdown: str, transcript: str) -> str:
    topic_match = _TOPIC_LINE_RE.search(markdown)
    if topic_match is not None and topic_match.group(1).strip():
        return topic_match.group(1).strip()
    title_match = _H1_LINE_RE.search(markdown)
    if title_match is not None and title_match.group(1).strip():
        return title_match.group(1).strip()
    return transcript.strip()[:160]


class DiagramEnrichingNoteGenerator:
    """``NoteGenerator`` wrapper that delegates diagram creation to a :class:`DiagramGenerator`.

    Preserves the exact :class:`NoteGenerator` protocol surface. When ``options.diagrams_enabled``
    is ``True`` and the base notes do not already contain a diagram, it generates one and merges
    it into the parsed :class:`NoteDocument` AST (when a ``NoteParser`` is provided) or appends
    a contract ``::: diagram`` block directly.
    """

    def __init__(
        self,
        *,
        base_generator: NoteGenerator,
        diagram_agent: DiagramGenerator,
        parser: NoteParser | None = None,
    ) -> None:
        self._base_generator = base_generator
        self._diagram_agent = diagram_agent
        self._parser = parser

    async def generate_markdown(self, transcript: str, options: GenerationOptions) -> str:
        """Generate notes and optionally enrich them with a diagram sub-agent call."""
        markdown = await self._base_generator.generate_markdown(transcript, options)
        if not options.diagrams_enabled or "::: diagram" in markdown:
            return markdown

        concept = _infer_diagram_concept(markdown, transcript)
        language = (
            options.bilingual.primary_language
            if options.bilingual is not None
            else options.language
        )
        diagram = await self._diagram_agent.generate_diagram(
            concept,
            context=transcript,
            language=language,
            domain_subject=options.domain_subject,
        )

        if self._parser is not None:
            document = self._parser.parse(markdown)
            enriched = merge_diagram_into_document(document, diagram)
            return document_to_markdown(enriched)

        safe_caption = diagram.caption.replace('"', "'")
        diagram_block = f'\n::: diagram "{safe_caption}"\n{diagram.svg}\n:::\n'
        return markdown.rstrip() + "\n" + diagram_block
