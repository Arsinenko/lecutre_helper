"""Allowlist-backed template registry (Phase 5).

Implements :class:`~lecture_helper.domain.interfaces.TemplateRegistry`.
Every lookup is validated against a fixed ``frozenset`` allowlist so path
traversal (e.g. ``../../etc/passwd``) can never reach Jinja's loader or the
filesystem.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

from lecture_helper.domain.errors import TemplateNotAllowedError

#: Logical template name -> package-relative Jinja2 template filename.
TEMPLATE_MAP: Final[Mapping[str, str]] = MappingProxyType(
    {
        "default": "base.html.j2",
        "study_guide": "base.html.j2",
        "print": "print.html.j2",
    }
)

#: Allowlisted logical template names.
ALLOWED_TEMPLATES: Final[frozenset[str]] = frozenset(TEMPLATE_MAP.keys())

#: Allowlisted resolved template filenames (keeps ``resolve`` idempotent when
#: ``LectureProcessingService`` resolves once and the renderer re-validates).
_ALLOWED_FILES: Final[frozenset[str]] = frozenset(TEMPLATE_MAP.values())


class StaticTemplateRegistry:
    """Resolves allowlisted template names to safe package-relative filenames."""

    def __init__(self, templates: Mapping[str, str] | None = None) -> None:
        mapping = TEMPLATE_MAP if templates is None else dict(templates)
        self._mapping: Mapping[str, str] = MappingProxyType(dict(mapping))
        self._allowed_names: frozenset[str] = frozenset(self._mapping.keys())
        self._allowed_files: frozenset[str] = frozenset(self._mapping.values())

    @property
    def allowed_names(self) -> frozenset[str]:
        """Logical template names accepted by this registry."""
        return self._allowed_names

    def resolve(self, template_name: str) -> str:
        """Return the allowlisted template filename or raise ``TemplateNotAllowedError``."""
        if template_name in self._allowed_names:
            return self._mapping[template_name]
        if template_name in self._allowed_files:
            return template_name
        msg = f"template {template_name!r} is not in the allowlist"
        raise TemplateNotAllowedError(msg)
