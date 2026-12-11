"""Note generation adapters (OpenAI chat + optional diagram sub-agent, Phase 4)."""

from lecture_helper.adapters.generation.diagram_agent import (
    DiagramEnrichingNoteGenerator,
    DiagramGenerator,
    OpenAIDiagramAgent,
    merge_diagram_into_document,
)
from lecture_helper.adapters.generation.openai_notes import OpenAIChatNoteGenerator

__all__ = [
    "DiagramEnrichingNoteGenerator",
    "DiagramGenerator",
    "OpenAIChatNoteGenerator",
    "OpenAIDiagramAgent",
    "merge_diagram_into_document",
]
