"""Read the limits and paths that backend.app owns, at the moment they are used."""
from __future__ import annotations

from types import ModuleType


def live() -> ModuleType:
    """backend.app holds these settings and tests replace them there. Imported late because it imports the callers."""
    from backend import app

    return app
