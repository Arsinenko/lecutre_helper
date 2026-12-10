"""Pure Pydantic domain models (Phase 1). No third-party runtime deps beyond pydantic."""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

_LANGUAGE_RE = r"^[a-z]{2}(?:-[A-Za-z]{2,4})?$"
_ANCHOR_RE = r"^[a-z0-9._-]*$"


class OutputFormat(StrEnum):
    """Final media type produced by the renderer."""

    html = "html"
    pdf = "pdf"


class BilingualSettings(BaseModel):
    """Dual-language contract: paired ``data-lang-primary`` / ``data-lang-secondary`` blocks."""

    model_config = ConfigDict(frozen=True)

    primary_language: str = Field(pattern=_LANGUAGE_RE)
    secondary_language: str = Field(pattern=_LANGUAGE_RE)
    mode: Literal["parallel", "toggled"] = "toggled"

    @model_validator(mode="after")
    def _languages_differ(self) -> BilingualSettings:
        if self.primary_language == self.secondary_language:
            msg = "bilingual primary and secondary languages must differ"
            raise ValueError(msg)
        return self


class GenerationOptions(BaseModel):
    """Knobs controlling note generation; frozen so services can share them safely."""

    model_config = ConfigDict(frozen=True)

    language: str = Field(default="en", pattern=_LANGUAGE_RE)
    bilingual: BilingualSettings | None = None
    domain_subject: str | None = None
    template_name: str = Field(default="default", min_length=1)
    diagrams_enabled: bool = False
    essentials_ratio: float = Field(default=0.5, ge=0.0, le=1.0)


class TextSource(BaseModel):
    """A lecture submitted as raw text."""

    kind: Literal["text"] = "text"
    text: str = Field(min_length=1)


class AudioSource(BaseModel):
    """A lecture submitted as audio; ``audio_ref`` is an opaque store handle, never bytes."""

    kind: Literal["audio"] = "audio"
    audio_ref: str = Field(min_length=1)
    filename: str | None = None


LectureSource = Annotated[TextSource | AudioSource, Field(discriminator="kind")]


class ParagraphBlock(BaseModel):
    """Free-form prose block."""

    kind: Literal["paragraph"] = "paragraph"
    text: str


class KeyBlock(BaseModel):
    """Core rules / definitions callout (``::: key``)."""

    kind: Literal["key"] = "key"
    title: str = ""
    items: list[str] = Field(default_factory=list)


class WarnBlock(BaseModel):
    """Warnings and edge-case callout (``::: warn``)."""

    kind: Literal["warn"] = "warn"
    title: str = ""
    items: list[str] = Field(default_factory=list)


class ExampleBlock(BaseModel):
    """Example / analogy callout; ``extra=True`` marks it strippable in essentials mode."""

    kind: Literal["example"] = "example"
    text: str
    extra: bool = False


class FormulaBlock(BaseModel):
    """Mathematical notation, rendered from LaTeX source."""

    kind: Literal["formula"] = "formula"
    latex: str
    display: bool = True


class TableBlock(BaseModel):
    """Markdown table with an optional caption."""

    kind: Literal["table"] = "table"
    markdown: str
    caption: str = ""


class DiagramBlock(BaseModel):
    """Inline SVG diagram with a descriptive caption."""

    kind: Literal["diagram"] = "diagram"
    svg: str
    caption: str = ""


BlockUnion = Annotated[
    ParagraphBlock | KeyBlock | WarnBlock | ExampleBlock | FormulaBlock | TableBlock | DiagramBlock,
    Field(discriminator="kind"),
]


class ExecutiveSummary(BaseModel):
    """Cheat-sheet block: summary table plus core formulas, rendered first."""

    summary_table: str = ""
    core_formulas: list[str] = Field(default_factory=list)


class Section(BaseModel):
    """Heading-anchored section of the note document."""

    anchor: str = Field(default="", pattern=_ANCHOR_RE)
    title: str
    blocks: list[BlockUnion] = Field(default_factory=list)


class NoteDocument(BaseModel):
    """Parsed intermediate AST; services enforce non-empty metadata and blocks."""

    title: str
    unit: str
    topic: str
    executive_summary: ExecutiveSummary | None = None
    sections: list[Section] = Field(default_factory=list)


class RenderedDocument(BaseModel):
    """Final rendered artifact handed to the API layer."""

    media_type: str
    filename: str
    payload: bytes


LECTURE_SOURCE_ADAPTER: TypeAdapter[LectureSource] = TypeAdapter(LectureSource)
BLOCK_ADAPTER: TypeAdapter[BlockUnion] = TypeAdapter(BlockUnion)
