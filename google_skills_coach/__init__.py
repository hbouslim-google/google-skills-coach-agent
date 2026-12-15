"""Google Skills Learning Roadmap & Certification Coach Agent package."""

from __future__ import annotations

__version__ = "0.1.0"

try:
    from google_skills_coach.agent import app, create_runner, root_agent, session_service

    __all__ = ["__version__", "app", "create_runner", "root_agent", "session_service"]
except ImportError:  # pragma: no cover - allows importing tools/observability in minimal environments
    __all__ = ["__version__"]
