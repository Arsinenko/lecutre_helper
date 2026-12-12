"""FastAPI wiring: the only place concrete adapters are imported (Phase 6)."""

from lecture_helper.api.app import app, create_app

__all__ = ["app", "create_app"]
