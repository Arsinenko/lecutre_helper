"""OpenAI-compatible chat note generator adapter (Phase 4)."""

from __future__ import annotations

import json
import re
from typing import Final

import openai
from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionMessageParam

from lecture_helper.adapters.settings import OpenAISettings, create_async_openai_client
from lecture_helper.domain.errors import EmptyTranscriptError, GenerationFailedError
from lecture_helper.domain.models import GenerationOptions

_MAX_TOKEN_CEILING: Final = 16_384
_MIN_TOKEN_FLOOR: Final = 256
_BILINGUAL_TOKEN_MULTIPLIER: Final = 1.5
_DIAGRAM_TOKEN_BONUS: Final = 512

_LANG_PRIMARY_ATTR: Final = 'data-lang-primary="'
_LANG_SECONDARY_ATTR: Final = 'data-lang-secondary="'

_H1_RE: Final = re.compile(r"(?m)^#\s+\S")
_UNIT_RE: Final = re.compile(r"(?m)^\*\*Unit:\*\*\s+\S")
_TOPIC_RE: Final = re.compile(r"(?m)^\*\*Topic:\*\*\s+\S")
_H2_RE: Final = re.compile(r"(?m)^##\s+\S")
_OPEN_FENCE_RE: Final = re.compile(r"^```(?:markdown|md|json|text|svg|html|xml)?\s*$")
_DIRECTIVE_OPEN_RE: Final = re.compile(r"^:::\s+\S")
_DIRECTIVE_CLOSE_RE: Final = re.compile(r"^:::\s*$")
_FORBIDDEN_HTML_RE: Final = re.compile(r"(?i)<\s*(?:script|iframe)\b|javascript\s*:")
_DIAGRAM_MARKER_RE: Final = re.compile(r"(?im)^:::\s+diagram\b|<\s*svg\b")


def build_system_prompt(options: GenerationOptions) -> str:
    """Build the system prompt encoding the LLM Output Contract."""
    subject_line = (
        f"- Academic domain / subject: {options.domain_subject}."
        if options.domain_subject
        else "- Academic domain / subject: infer faithfully from the transcript."
    )
    essentials_pct = round(options.essentials_ratio * 100)
    extra_pct = 100 - essentials_pct

    if options.diagrams_enabled:
        diagram_rules = (
            "- Inline vector diagrams ARE enabled. Include clean, self-contained inline "
            '`<svg viewBox="0 0 600 320">...</svg>` diagrams when visually helpful, using CSS '
            "theme variables (`var(--text)`, `var(--accent)`, `var(--muted)`, `var(--border)`). "
            'Wrap each diagram in `::: diagram "<Descriptive caption>"` ... `:::` with a clear '
            "`<figcaption>` or fence caption. Never include `<script>`, `on*` handlers, or "
            "external URLs inside `<svg>`."
        )
    else:
        diagram_rules = (
            "- Inline vector diagrams are DISABLED. Do NOT emit `::: diagram` blocks or "
            "`<svg>` elements."
        )

    if options.bilingual is not None:
        primary = options.bilingual.primary_language
        secondary = options.bilingual.secondary_language
        bilingual_rules = (
            f"- Bilingual mode IS enabled (`{options.bilingual.mode}`): primary language "
            f"`{primary}`, secondary language `{secondary}`.\n"
            f'- Every bilingual content block MUST pair `data-lang-primary="{primary}"` with '
            f'a matching `data-lang-secondary="{secondary}"` sibling element (strict 1-to-1 '
            "count parity)."
        )
    else:
        bilingual_rules = f"- Write all study notes in language `{options.language}`."

    return "\n".join(
        [
            "You are an expert academic note-taker producing structured study guides.",
            "Follow the exact Markdown Output Contract below. Output raw Markdown only "
            "(do NOT wrap the entire document in a code fence).",
            "",
            "## Required Document Structure",
            "1. **Metadata Header** at the very top:",
            "   ```",
            "   # <Course or Lecture Title>",
            "",
            "   **Unit:** <Lecture or Unit number>",
            "   **Topic:** <Main topic title>",
            "   ```",
            "2. **Executive Summary (Cheat Sheet)** immediately after the metadata header:",
            "   ```",
            "   ::: summary",
            "   | Concept | Summary |",
            "   | --- | --- |",
            "   | ... | ... |",
            "",
            "   $$",
            "   <core formula>",
            "   $$",
            "   :::",
            "   ```",
            "3. **Sections** (`## <Section Title>`, at least one section) using semantic blocks:",
            "   - Core rules / definitions: `::: key <Optional Title>` with `- ...` items "
            "and `:::`",
            "   - Warnings / pitfalls / nuances: `::: warn <Optional Title>` with `- ...` items "
            "and `:::`",
            "   - Examples / analogies / professor anecdotes (hidden in essentials-only review "
            "mode): `::: example extra` ... `:::`",
            '   - Comparative tables: `::: table "<Caption>"` with Markdown table and `:::`',
            "   - Mathematical formulas: display `$$ ... $$` and inline `\\(...\\)`",
            "",
            "## Generation Controls",
            subject_line,
            bilingual_rules,
            diagram_rules,
            f"- Balance content approximately {essentials_pct}% essentials (definitions, rules, "
            f"formulas, summary tables) and {extra_pct}% `::: example extra` elaborations.",
            "",
            "## Strict Safety & Formatting Rules",
            "- Every `::: <kind>` block MUST be closed by a standalone `:::` line.",
            "- Never output `<script>`, `<iframe>`, `on*` event attributes, or `javascript:` URLs.",
            "- Stay faithful to the lecture transcript; do not fabricate formulas or claims.",
        ]
    )


def build_user_prompt(transcript: str, options: GenerationOptions) -> str:
    """Build the user message containing the lecture transcript and option summary."""
    header_parts = [f"Language: {options.language}"]
    if options.domain_subject:
        header_parts.append(f"Subject: {options.domain_subject}")
    if options.bilingual is not None:
        header_parts.append(
            f"Bilingual: {options.bilingual.primary_language} / "
            f"{options.bilingual.secondary_language} ({options.bilingual.mode})"
        )
    header_parts.append(f"Diagrams: {'enabled' if options.diagrams_enabled else 'disabled'}")
    header_parts.append(f"Essentials ratio: {options.essentials_ratio:.2f}")

    return (
        "Generate complete study notes following the Output Contract for the lecture below.\n"
        f"Options: {' | '.join(header_parts)}\n\n"
        "<transcript>\n"
        f"{transcript.strip()}\n"
        "</transcript>"
    )


def compute_generation_params(
    options: GenerationOptions, settings: OpenAISettings
) -> tuple[float, int]:
    """Derive deterministic ``(temperature, max_tokens)`` from options and settings."""
    temperature = settings.llm_temperature
    if options.essentials_ratio >= 0.8:
        temperature = max(0.0, temperature - 0.05)
    elif options.essentials_ratio <= 0.2:
        temperature = min(2.0, temperature + 0.1)
    temperature = round(temperature, 3)

    max_tokens = settings.llm_max_tokens
    if options.bilingual is not None:
        max_tokens = int(max_tokens * _BILINGUAL_TOKEN_MULTIPLIER)
    if options.diagrams_enabled:
        max_tokens += _DIAGRAM_TOKEN_BONUS
    max_tokens = max(_MIN_TOKEN_FLOOR, min(max_tokens, _MAX_TOKEN_CEILING))
    return temperature, max_tokens


def _unwrap_outer_code_fence(text: str) -> str:
    """Unwrap a single top-level fenced code block without touching inner code blocks."""
    lines = text.split("\n")
    if len(lines) < 2:
        return text
    if not _OPEN_FENCE_RE.match(lines[0].strip()):
        return text
    if lines[-1].strip() != "```":
        return text

    inner_lines = lines[1:-1]
    fence_depth = 0
    for line in inner_lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            if fence_depth == 0:
                fence_depth = 1
            elif stripped == "```":
                fence_depth = 0
    if fence_depth != 0:
        return text
    return "\n".join(inner_lines).strip()


def _extract_json_markdown(text: str) -> str | None:
    """If ``text`` is a JSON object wrapping Markdown content, return that string."""
    if not (text.startswith("{") and text.endswith("}")):
        return None
    try:
        parsed: object = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(parsed, dict):
        return None
    for key in ("markdown", "content", "notes"):
        candidate = parsed.get(key)
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()
    return None


def extract_contract_markdown(raw_output: str) -> str:
    """Normalise raw LLM text, unwrapping accidental outer fences or JSON wrappers."""
    cleaned = raw_output.replace("\r\n", "\n").replace("\r", "\n").strip()
    for _ in range(2):
        unwrapped = _unwrap_outer_code_fence(cleaned)
        from_json = _extract_json_markdown(unwrapped)
        next_value = from_json if from_json is not None else unwrapped
        if next_value == cleaned:
            break
        cleaned = next_value
    return cleaned


def validate_contract_markdown(markdown: str, options: GenerationOptions) -> list[str]:
    """Return a list of Output Contract violations found in ``markdown``."""
    violations: list[str] = []
    if not markdown.strip():
        return ["output is empty"]

    if not _H1_RE.search(markdown):
        violations.append("missing top-level '# <Title>' metadata header")
    if not _UNIT_RE.search(markdown):
        violations.append("missing '**Unit:** <unit>' metadata line")
    if not _TOPIC_RE.search(markdown):
        violations.append("missing '**Topic:** <topic>' metadata line")
    if not _H2_RE.search(markdown):
        violations.append("missing at least one '## <Section>' heading")

    depth = 0
    for line in markdown.splitlines():
        stripped = line.strip()
        if _DIRECTIVE_CLOSE_RE.match(stripped):
            depth -= 1
            if depth < 0:
                violations.append("unmatched closing ':::' directive fence")
                break
        elif _DIRECTIVE_OPEN_RE.match(stripped):
            depth += 1
    else:
        if depth != 0:
            violations.append("unclosed ':::' directive block")

    if options.bilingual is not None:
        primary_count = markdown.count(_LANG_PRIMARY_ATTR)
        secondary_count = markdown.count(_LANG_SECONDARY_ATTR)
        if primary_count == 0 or secondary_count == 0 or primary_count != secondary_count:
            violations.append(
                "bilingual output must contain equal, non-zero counts of "
                'data-lang-primary="..." and data-lang-secondary="..." attributes'
            )

    if not options.diagrams_enabled and _DIAGRAM_MARKER_RE.search(markdown):
        violations.append("diagrams are disabled but output contains '::: diagram' or '<svg>'")

    if _FORBIDDEN_HTML_RE.search(markdown):
        violations.append("output contains forbidden active HTML (<script>, <iframe>, javascript:)")

    return violations


def _build_repair_prompt(violations: list[str]) -> str:
    bullet_list = "\n".join(f"- {item}" for item in violations)
    return (
        "Your previous response violated the Output Contract:\n"
        f"{bullet_list}\n\n"
        "Return the complete corrected study notes in raw contract Markdown only, "
        "preserving all lecture content while fixing every violation above."
    )


async def request_chat_completion(
    client: AsyncOpenAI,
    *,
    model: str,
    messages: list[ChatCompletionMessageParam],
    temperature: float,
    max_tokens: int,
) -> str:
    """Invoke chat completions and map SDK failures into :class:`GenerationFailedError`."""
    try:
        completion = await client.chat.completions.create(
            model=model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
        )
    except openai.APITimeoutError as exc:
        msg = "note generation request timed out"
        raise GenerationFailedError(msg, code="generation_timeout") from exc
    except openai.RateLimitError as exc:
        msg = "note generation rate limit exceeded"
        raise GenerationFailedError(msg, code="generation_rate_limited") from exc
    except openai.APIStatusError as exc:
        msg = f"note generation upstream returned HTTP {exc.status_code}"
        raise GenerationFailedError(msg, code="generation_upstream_error") from exc
    except openai.APIConnectionError as exc:
        msg = "could not connect to note generation upstream"
        raise GenerationFailedError(msg, code="generation_connection_error") from exc
    except openai.OpenAIError as exc:
        msg = "note generation upstream request failed"
        raise GenerationFailedError(msg, code="generation_upstream_error") from exc

    if not completion.choices:
        msg = "note generation upstream returned no choices"
        raise GenerationFailedError(msg, code="generation_empty")

    content = completion.choices[0].message.content
    if content is None or not content.strip():
        msg = "note generation upstream returned an empty message"
        raise GenerationFailedError(msg, code="generation_empty")
    return content


class OpenAIChatNoteGenerator:
    """``NoteGenerator`` adapter backed by an OpenAI-compatible chat completions API."""

    def __init__(
        self,
        settings: OpenAISettings,
        *,
        client: AsyncOpenAI | None = None,
    ) -> None:
        self._settings = settings
        self._client = client or create_async_openai_client(settings)

    async def generate_markdown(self, transcript: str, options: GenerationOptions) -> str:
        """Generate contract-compliant study notes with one deterministic repair pass."""
        if not transcript.strip():
            msg = "transcript must not be empty"
            raise EmptyTranscriptError(msg)

        transcript_bytes = len(transcript.encode("utf-8"))
        if transcript_bytes > self._settings.max_transcript_bytes:
            msg = (
                f"transcript size ({transcript_bytes} bytes) exceeds limit of "
                f"{self._settings.max_transcript_bytes} bytes"
            )
            raise GenerationFailedError(msg, code="transcript_too_large")

        system_prompt = build_system_prompt(options)
        user_prompt = build_user_prompt(transcript, options)
        temperature, max_tokens = compute_generation_params(options, self._settings)

        messages: list[ChatCompletionMessageParam] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        raw_first = await request_chat_completion(
            self._client,
            model=self._settings.openai_chat_model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        markdown = extract_contract_markdown(raw_first)
        violations = validate_contract_markdown(markdown, options)
        if not violations:
            return markdown

        repair_messages: list[ChatCompletionMessageParam] = [
            *messages,
            {"role": "assistant", "content": raw_first},
            {"role": "user", "content": _build_repair_prompt(violations)},
        ]
        raw_repaired = await request_chat_completion(
            self._client,
            model=self._settings.openai_chat_model,
            messages=repair_messages,
            temperature=0.0,
            max_tokens=max_tokens,
        )
        repaired_markdown = extract_contract_markdown(raw_repaired)
        remaining = validate_contract_markdown(repaired_markdown, options)
        if remaining:
            details = "; ".join(remaining)
            msg = f"generated notes violated output contract after repair: {details}"
            raise GenerationFailedError(msg, code="contract_violation")
        return repaired_markdown
