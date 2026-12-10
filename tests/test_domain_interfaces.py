"""Protocol conformance of trivial fakes via runtime_checkable isinstance."""

from typing import BinaryIO

from lecture_helper.domain.interfaces import (
    AudioTranscriber,
    DocumentRenderer,
    HTMLSanitizer,
    NoteGenerator,
    NoteParser,
    TemplateRegistry,
)
from lecture_helper.domain.models import GenerationOptions, NoteDocument, OutputFormat


class FakeTranscriber:
    async def transcribe(self, audio_source: BinaryIO, *, filename: str) -> str:
        return "transcript"


class FakeGenerator:
    async def generate_markdown(self, transcript: str, options: GenerationOptions) -> str:
        return "# notes"


class FakeParser:
    def parse(self, markdown: str) -> NoteDocument:
        return NoteDocument(title="t", unit="1", topic="t")


class FakeRenderer:
    def render(
        self, markdown_content: str, template_name: str, output_format: OutputFormat
    ) -> bytes:
        return b"<html/>"


class FakeSanitizer:
    def sanitize(self, html: str) -> str:
        return html


class FakeRegistry:
    def resolve(self, template_name: str) -> str:
        return template_name


def test_fakes_conform_to_protocols() -> None:
    assert isinstance(FakeTranscriber(), AudioTranscriber)
    assert isinstance(FakeGenerator(), NoteGenerator)
    assert isinstance(FakeParser(), NoteParser)
    assert isinstance(FakeRenderer(), DocumentRenderer)
    assert isinstance(FakeSanitizer(), HTMLSanitizer)
    assert isinstance(FakeRegistry(), TemplateRegistry)


def test_non_conforming_object_is_rejected() -> None:
    assert not isinstance(object(), NoteParser)
    assert not isinstance(object(), AudioTranscriber)
