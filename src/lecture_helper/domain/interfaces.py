"""Abstractions the core services depend on (Phase 1).

All members are ``typing.Protocol`` with ``runtime_checkable`` so services can
assert structural conformance without importing concrete adapters.
"""

from typing import BinaryIO, Protocol, runtime_checkable

from lecture_helper.domain.models import GenerationOptions, NoteDocument, OutputFormat


@runtime_checkable
class AudioTranscriber(Protocol):
    """Turns uploaded audio bytes into plain text."""

    async def transcribe(self, audio_source: BinaryIO, *, filename: str) -> str: ...


@runtime_checkable
class NoteGenerator(Protocol):
    """Produces Markdown following the LLM output contract."""

    async def generate_markdown(self, transcript: str, options: GenerationOptions) -> str: ...


@runtime_checkable
class NoteParser(Protocol):
    """Parses contract Markdown into the :class:`NoteDocument` AST."""

    def parse(self, markdown: str) -> NoteDocument: ...


@runtime_checkable
class DocumentRenderer(Protocol):
    """Renders contract Markdown (or an AST) into final HTML or PDF bytes."""

    def render(
        self, markdown_content: str, template_name: str, output_format: OutputFormat
    ) -> bytes: ...


@runtime_checkable
class HTMLSanitizer(Protocol):
    """Applies the nh3 allowlist policy to generated HTML."""

    def sanitize(self, html: str) -> str: ...


@runtime_checkable
class TemplateRegistry(Protocol):
    """Resolves a template name from a fixed allowlist.

    Raises ``TemplateNotAllowedError`` for anything off the allowlist;
    implementations must never touch the filesystem with the raw name.
    """

    def resolve(self, template_name: str) -> str: ...
