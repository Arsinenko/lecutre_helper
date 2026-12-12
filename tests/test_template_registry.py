"""Unit tests for the allowlist-backed template registry (Phase 5.1)."""

from __future__ import annotations

import pytest

from lecture_helper.domain.errors import TemplateNotAllowedError
from lecture_helper.domain.interfaces import TemplateRegistry
from lecture_helper.templates.registry import ALLOWED_TEMPLATES, StaticTemplateRegistry


def test_registry_conforms_to_protocol() -> None:
    registry = StaticTemplateRegistry()
    assert isinstance(registry, TemplateRegistry)
    assert "default" in registry.allowed_names
    assert registry.allowed_names == ALLOWED_TEMPLATES


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("default", "base.html.j2"),
        ("study_guide", "base.html.j2"),
        ("print", "print.html.j2"),
        # Idempotent resolution when service resolves once and renderer re-validates.
        ("base.html.j2", "base.html.j2"),
        ("print.html.j2", "print.html.j2"),
    ],
)
def test_allowlisted_templates_resolve(name: str, expected: str) -> None:
    registry = StaticTemplateRegistry()
    assert registry.resolve(name) == expected


@pytest.mark.parametrize(
    "bad_name",
    [
        "",
        "../../etc/passwd",
        "../base.html.j2",
        "/etc/passwd",
        "partials/base.css.j2",
        "default/../../etc/passwd",
        "unknown_template",
    ],
)
def test_path_traversal_and_unknown_templates_rejected(bad_name: str) -> None:
    registry = StaticTemplateRegistry()
    with pytest.raises(TemplateNotAllowedError) as exc_info:
        registry.resolve(bad_name)
    assert exc_info.value.code == "template_not_allowed"
