"""Unit tests for ``OpenAIDiagramAgent`` and AST diagram merging (Phase 4)."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from lecture_helper.adapters.generation.diagram_agent import (
    DiagramEnrichingNoteGenerator,
    DiagramGenerator,
    OpenAIDiagramAgent,
    merge_diagram_into_document,
)
from lecture_helper.adapters.settings import OpenAISettings, create_async_openai_client
from lecture_helper.domain.errors import GenerationFailedError
from lecture_helper.domain.interfaces import NoteGenerator
from lecture_helper.domain.models import (
    DiagramBlock,
    GenerationOptions,
    NoteDocument,
    ParagraphBlock,
    Section,
)

VALID_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 320">'
    '<line x1="40" y1="280" x2="560" y2="280" stroke="var(--text)"/>'
    '<line x1="80" y1="240" x2="500" y2="60" stroke="var(--accent)"/>'
    "</svg>"
)
VALID_DIAGRAM_RESPONSE = f"{VALID_SVG}\n<figcaption>Supply and demand equilibrium</figcaption>"


def _settings() -> OpenAISettings:
    return OpenAISettings(
        _env_file=None,  # type: ignore[call-arg]
        openai_api_key=SecretStr("sk-diagram-test"),
        openai_base_url="https://mock-openai.test/v1",
        openai_chat_model="gpt-4o",
        openai_diagram_model="gpt-4o-svg",
        llm_timeout_seconds=10.0,
        llm_max_retries=0,
    )


def _completion(content: str) -> dict[str, Any]:
    return {
        "id": "chatcmpl-diagram",
        "object": "chat.completion",
        "created": 1_700_000_000,
        "model": "gpt-4o-svg",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
    }


def _build_agent(
    transport: httpx.MockTransport,
) -> tuple[OpenAIDiagramAgent, httpx.AsyncClient]:
    settings = _settings()
    http_client = httpx.AsyncClient(transport=transport)
    client = create_async_openai_client(settings, http_client=http_client)
    return OpenAIDiagramAgent(settings, client=client), http_client


def test_diagram_agent_conforms_to_protocol() -> None:
    agent, _ = _build_agent(
        httpx.MockTransport(
            lambda _req: httpx.Response(200, json=_completion(VALID_DIAGRAM_RESPONSE))
        )
    )
    assert isinstance(agent, DiagramGenerator)


async def test_diagram_agent_happy_path_accepts_svg_xmlns_and_caption() -> None:
    recorded: list[dict[str, Any]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        recorded.append(json.loads(request.content))
        return httpx.Response(200, json=_completion(VALID_DIAGRAM_RESPONSE))

    agent, http_client = _build_agent(httpx.MockTransport(handle))
    async with http_client:
        diagram = await agent.generate_diagram(
            "Market Equilibrium",
            context="Supply rises with price while demand falls.",
            language="en",
            domain_subject="Microeconomics",
        )

    assert diagram.svg == VALID_SVG
    assert diagram.caption == "Supply and demand equilibrium"
    assert len(recorded) == 1
    assert recorded[0]["model"] == "gpt-4o-svg"
    assert "<svg>" in recorded[0]["messages"][0]["content"]
    assert "<figcaption>" in recorded[0]["messages"][0]["content"]


async def test_diagram_agent_extracts_json_payload() -> None:
    payload = json.dumps({"svg": VALID_SVG, "caption": "Equilibrium graph"})
    agent, http_client = _build_agent(
        httpx.MockTransport(lambda _req: httpx.Response(200, json=_completion(payload)))
    )
    async with http_client:
        diagram = await agent.generate_diagram("Market Equilibrium")

    assert diagram.svg == VALID_SVG
    assert diagram.caption == "Equilibrium graph"


async def test_diagram_agent_repairs_unsafe_svg_once_then_succeeds() -> None:
    unsafe = (
        '<svg viewBox="0 0 100 100" onload="alert(1)"><script>x()</script></svg>'
        "<figcaption>Bad</figcaption>"
    )
    responses = [unsafe, VALID_DIAGRAM_RESPONSE]
    recorded: list[dict[str, Any]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        recorded.append(json.loads(request.content))
        return httpx.Response(200, json=_completion(responses.pop(0)))

    agent, http_client = _build_agent(httpx.MockTransport(handle))
    async with http_client:
        diagram = await agent.generate_diagram("Market Equilibrium")

    assert diagram.svg == VALID_SVG
    assert len(recorded) == 2
    assert recorded[1]["temperature"] == 0.0


async def test_diagram_agent_errors_when_repair_still_invalid() -> None:
    calls = 0

    def handle(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=_completion("Not an SVG at all"))

    agent, http_client = _build_agent(httpx.MockTransport(handle))
    async with http_client:
        with pytest.raises(GenerationFailedError) as excinfo:
            await agent.generate_diagram("Market Equilibrium")

    assert excinfo.value.code == "diagram_contract_violation"
    assert calls == 2


def test_merge_diagram_into_document_by_anchor_and_index() -> None:
    doc = NoteDocument(
        title="Microeconomics",
        unit="Lecture 2",
        topic="Market Equilibrium",
        sections=[
            Section(anchor="intro", title="Intro", blocks=[ParagraphBlock(text="Overview.")]),
            Section(anchor="curves", title="Curves", blocks=[ParagraphBlock(text="Axes.")]),
        ],
    )
    diagram = DiagramBlock(svg=VALID_SVG, caption="Supply curve")

    merged = merge_diagram_into_document(doc, diagram, section_anchor="curves")

    assert len(doc.sections[1].blocks) == 1  # Original AST is untouched.
    assert len(merged.sections[1].blocks) == 2
    assert merged.sections[1].blocks[-1] == diagram

    with pytest.raises(GenerationFailedError) as excinfo:
        merge_diagram_into_document(doc, diagram, section_anchor="nonexistent")
    assert excinfo.value.code == "diagram_merge_failed"

    empty_doc = NoteDocument(title="T", unit="U", topic="P")
    with pytest.raises(GenerationFailedError) as empty_exc:
        merge_diagram_into_document(empty_doc, diagram)
    assert empty_exc.value.code == "diagram_merge_failed"


async def test_diagram_enriching_note_generator_preserves_protocol_and_merges_ast() -> None:
    class _FakeBaseGenerator:
        async def generate_markdown(self, transcript: str, options: GenerationOptions) -> str:
            return (
                "# Microeconomics\n\n"
                "**Unit:** Lecture 2\n"
                "**Topic:** Equilibrium\n\n"
                "## Intro\n\n"
                "Text.\n"
            )

    class _FakeDiagramAgent:
        def __init__(self) -> None:
            self.calls = 0

        async def generate_diagram(
            self,
            concept: str,
            *,
            context: str = "",
            language: str = "en",
            domain_subject: str | None = None,
        ) -> DiagramBlock:
            self.calls += 1
            return DiagramBlock(svg=VALID_SVG, caption=f"{concept} diagram")

    class _FakeParser:
        def parse(self, markdown: str) -> NoteDocument:
            return NoteDocument(
                title="Microeconomics",
                unit="Lecture 2",
                topic="Equilibrium",
                sections=[
                    Section(
                        anchor="intro",
                        title="Intro",
                        blocks=[ParagraphBlock(text="Text.")],
                    )
                ],
            )

    diagram_agent = _FakeDiagramAgent()
    enricher = DiagramEnrichingNoteGenerator(
        base_generator=_FakeBaseGenerator(),
        diagram_agent=diagram_agent,
        parser=_FakeParser(),
    )
    assert isinstance(enricher, NoteGenerator)

    # Disabled: sub-agent not invoked.
    plain = await enricher.generate_markdown("transcript text", GenerationOptions())
    assert diagram_agent.calls == 0
    assert "::: diagram" not in plain

    # Enabled: sub-agent invoked and merged into AST then serialised back.
    enriched = await enricher.generate_markdown(
        "transcript text", GenerationOptions(diagrams_enabled=True)
    )
    assert diagram_agent.calls == 1
    assert '::: diagram "Equilibrium diagram"' in enriched
    assert VALID_SVG in enriched
