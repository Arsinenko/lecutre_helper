"""Unit tests for ``OpenAIChatNoteGenerator`` using ``httpx.MockTransport``."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from lecture_helper.adapters.generation.openai_notes import (
    OpenAIChatNoteGenerator,
    build_system_prompt,
    compute_generation_params,
    extract_contract_markdown,
    validate_contract_markdown,
)
from lecture_helper.adapters.settings import OpenAISettings, create_async_openai_client
from lecture_helper.domain.errors import EmptyTranscriptError, GenerationFailedError
from lecture_helper.domain.interfaces import NoteGenerator
from lecture_helper.domain.models import BilingualSettings, GenerationOptions

TRANSCRIPT = (
    "In today's microeconomics lecture we cover consumer choice, budget constraints, "
    "indifference curves, and the marginal rate of substitution."
)

VALID_MARKDOWN = """# Microeconomics

**Unit:** Lecture 4
**Topic:** Consumer Choice

::: summary
| Concept | Meaning |
| --- | --- |
| MRS | Rate of substitution along an indifference curve |

$$
MRS = \\frac{MU_x}{MU_y}
$$
:::

## Budget Constraint

::: key Core Rule
- Consumers maximize utility subject to income.
:::

::: warn Common Pitfall
- Do not confuse slope of the budget line with marginal utility.
:::

::: example extra
Buying coffee and pastries with a fixed weekly budget.
:::
"""


def _settings(*, max_transcript_bytes: int = 8192) -> OpenAISettings:
    return OpenAISettings(
        _env_file=None,  # type: ignore[call-arg]
        openai_api_key=SecretStr("sk-chat-test"),
        openai_base_url="https://mock-openai.test/v1",
        openai_chat_model="gpt-4o-test",
        max_transcript_bytes=max_transcript_bytes,
        llm_timeout_seconds=10.0,
        llm_max_retries=0,
        llm_temperature=0.2,
        llm_max_tokens=2048,
    )


def _chat_completion_payload(content: str | None) -> dict[str, Any]:
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "created": 1_700_000_000,
        "model": "gpt-4o-test",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
    }


def _build_generator(
    transport: httpx.MockTransport,
    *,
    max_transcript_bytes: int = 8192,
) -> tuple[OpenAIChatNoteGenerator, httpx.AsyncClient]:
    settings = _settings(max_transcript_bytes=max_transcript_bytes)
    http_client = httpx.AsyncClient(transport=transport)
    client = create_async_openai_client(settings, http_client=http_client)
    return OpenAIChatNoteGenerator(settings, client=client), http_client


def test_conforms_to_note_generator_protocol() -> None:
    transport = httpx.MockTransport(
        lambda _req: httpx.Response(200, json=_chat_completion_payload(VALID_MARKDOWN))
    )
    generator, _ = _build_generator(transport)
    assert isinstance(generator, NoteGenerator)


def test_system_prompt_encodes_all_contract_markers() -> None:
    options = GenerationOptions(
        language="es",
        bilingual=BilingualSettings(primary_language="es", secondary_language="en", mode="toggled"),
        domain_subject="Microeconomics",
        diagrams_enabled=True,
        essentials_ratio=0.7,
    )
    prompt = build_system_prompt(options)

    for marker in (
        "**Unit:**",
        "**Topic:**",
        "::: summary",
        "::: key",
        "::: warn",
        "::: example extra",
        "::: table",
        "::: diagram",
        "<svg",
        'data-lang-primary="es"',
        'data-lang-secondary="en"',
        "Microeconomics",
    ):
        assert marker in prompt


def test_system_prompt_disables_diagrams_by_default() -> None:
    prompt = build_system_prompt(GenerationOptions())
    assert "DISABLED" in prompt


def test_compute_generation_params_reflects_options() -> None:
    settings = _settings()
    base_temp, base_tokens = compute_generation_params(GenerationOptions(), settings)
    bilingual_temp, bilingual_tokens = compute_generation_params(
        GenerationOptions(
            bilingual=BilingualSettings(primary_language="de", secondary_language="en"),
            diagrams_enabled=True,
            essentials_ratio=0.9,
        ),
        settings,
    )

    assert base_temp == 0.2
    assert base_tokens == 2048
    assert bilingual_temp < base_temp
    assert bilingual_tokens == int(2048 * 1.5) + 512


def test_extract_contract_markdown_unwraps_fences_and_json() -> None:
    fenced = f"```markdown\n{VALID_MARKDOWN.strip()}\n```"
    assert extract_contract_markdown(fenced) == VALID_MARKDOWN.strip()

    json_wrapped = "```json\n" + json.dumps({"markdown": VALID_MARKDOWN}) + "\n```"
    assert extract_contract_markdown(json_wrapped) == VALID_MARKDOWN.strip()

    with_inner_fence = VALID_MARKDOWN + "\n```python\nprint('hi')\n```\n"
    assert "```python" in extract_contract_markdown(with_inner_fence)


async def test_generate_markdown_happy_path() -> None:
    payloads: list[dict[str, Any]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        payloads.append(json.loads(request.content))
        return httpx.Response(
            200, json=_chat_completion_payload(f"```markdown\n{VALID_MARKDOWN}\n```")
        )

    generator, http_client = _build_generator(httpx.MockTransport(handle))
    async with http_client:
        result = await generator.generate_markdown(
            TRANSCRIPT, GenerationOptions(domain_subject="Economics")
        )

    assert result == VALID_MARKDOWN.strip()
    assert len(payloads) == 1
    assert payloads[0]["model"] == "gpt-4o-test"
    assert payloads[0]["messages"][0]["role"] == "system"
    assert "::: summary" in payloads[0]["messages"][0]["content"]
    assert TRANSCRIPT in payloads[0]["messages"][1]["content"]


async def test_malformed_output_retried_once_and_repaired() -> None:
    responses = [
        "Just plain prose with no metadata headers or sections.",
        VALID_MARKDOWN,
    ]
    recorded: list[dict[str, Any]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        recorded.append(json.loads(request.content))
        return httpx.Response(200, json=_chat_completion_payload(responses.pop(0)))

    generator, http_client = _build_generator(httpx.MockTransport(handle))
    async with http_client:
        result = await generator.generate_markdown(TRANSCRIPT, GenerationOptions())

    assert result == VALID_MARKDOWN.strip()
    assert len(recorded) == 2
    assert recorded[1]["temperature"] == 0.0
    repair_message = recorded[1]["messages"][-1]["content"]
    assert "**Unit:**" in repair_message
    assert "**Topic:**" in repair_message


async def test_malformed_output_still_invalid_after_repair_raises() -> None:
    calls = 0

    def handle(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=_chat_completion_payload("# Only a title\nNo metadata"))

    generator, http_client = _build_generator(httpx.MockTransport(handle))
    async with http_client:
        with pytest.raises(GenerationFailedError) as excinfo:
            await generator.generate_markdown(TRANSCRIPT, GenerationOptions())

    assert excinfo.value.code == "contract_violation"
    assert calls == 2


async def test_bilingual_mismatch_repaired_deterministically() -> None:
    unpaired = VALID_MARKDOWN + '\n<p data-lang-primary="es">Hola</p>\n'
    paired = (
        VALID_MARKDOWN
        + '\n<p data-lang-primary="es">Hola</p>\n<p data-lang-secondary="en">Hello</p>\n'
    )
    responses = [unpaired, paired]

    def handle(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_chat_completion_payload(responses.pop(0)))

    options = GenerationOptions(
        bilingual=BilingualSettings(primary_language="es", secondary_language="en")
    )
    generator, http_client = _build_generator(httpx.MockTransport(handle))
    async with http_client:
        result = await generator.generate_markdown(TRANSCRIPT, options)

    assert 'data-lang-primary="es"' in result
    assert 'data-lang-secondary="en"' in result


def test_validator_rejects_unbalanced_directives_and_unwanted_diagrams() -> None:
    broken = VALID_MARKDOWN + "\n::: key Unclosed\n- missing end\n"
    assert validate_contract_markdown(broken, GenerationOptions())

    with_svg = VALID_MARKDOWN + '\n::: diagram "Curve"\n<svg viewBox="0 0 10 10"></svg>\n:::\n'
    assert validate_contract_markdown(with_svg, GenerationOptions(diagrams_enabled=False))
    assert not validate_contract_markdown(with_svg, GenerationOptions(diagrams_enabled=True))


async def test_empty_and_oversize_transcript_rejected_before_network() -> None:
    calls = 0

    def handle(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=_chat_completion_payload(VALID_MARKDOWN))

    generator, http_client = _build_generator(httpx.MockTransport(handle), max_transcript_bytes=50)
    async with http_client:
        with pytest.raises(EmptyTranscriptError):
            await generator.generate_markdown("   ", GenerationOptions())

        with pytest.raises(GenerationFailedError) as excinfo:
            await generator.generate_markdown("a" * 51, GenerationOptions())

    assert excinfo.value.code == "transcript_too_large"
    assert calls == 0


@pytest.mark.parametrize(
    ("status_code", "expected_code"),
    [
        (429, "generation_rate_limited"),
        (502, "generation_upstream_error"),
    ],
)
async def test_api_status_errors_mapped(status_code: int, expected_code: str) -> None:
    def handle(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json={"error": {"message": "upstream failure"}})

    generator, http_client = _build_generator(httpx.MockTransport(handle))
    async with http_client:
        with pytest.raises(GenerationFailedError) as excinfo:
            await generator.generate_markdown(TRANSCRIPT, GenerationOptions())

    assert excinfo.value.code == expected_code


async def test_timeout_and_empty_message_mapped() -> None:
    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout", request=request)

    generator, http_client = _build_generator(httpx.MockTransport(timeout_handler))
    async with http_client:
        with pytest.raises(GenerationFailedError) as excinfo:
            await generator.generate_markdown(TRANSCRIPT, GenerationOptions())
    assert excinfo.value.code == "generation_timeout"

    empty_generator, empty_http = _build_generator(
        httpx.MockTransport(lambda _req: httpx.Response(200, json=_chat_completion_payload(None)))
    )
    async with empty_http:
        with pytest.raises(GenerationFailedError) as empty_exc:
            await empty_generator.generate_markdown(TRANSCRIPT, GenerationOptions())
    assert empty_exc.value.code == "generation_empty"
