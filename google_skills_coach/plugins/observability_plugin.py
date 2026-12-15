"""ADK Observability Plugin capturing explicit Intent vs. Outcome and OpenTelemetry spans."""

from __future__ import annotations

import time
from typing import Any, Optional

from google_skills_coach.observability.logging_utils import get_logger
from google_skills_coach.observability.tracing import get_tracer

try:
    from google.adk.plugins.base_plugin import BasePlugin  # type: ignore[import-untyped]
except ImportError:  # pragma: no cover - allows pure-stdlib unit tests without ADK installed
    class BasePlugin:  # type: ignore[no-redef]
        def __init__(self, name: str = "base") -> None:
            self.name = name

_LOGGER = get_logger("google_skills_coach.plugins.observability")
_TRACER = get_tracer("google_skills_coach.plugins.observability")


class ObservabilityPlugin(BasePlugin):
    """Logs explicit tool INTENT before execution and OUTCOME after execution."""

    def __init__(self, name: str = "google_skills_observability") -> None:
        super().__init__(name=name)
        self._inflight_start: dict[str, float] = {}

    def _call_key(self, tool_name: str, tool_context: Any) -> str:
        invocation_id = getattr(tool_context, "invocation_id", "local")
        return f"{invocation_id}:{tool_name}"

    async def before_tool_callback(
        self,
        *,
        tool: Any,
        tool_args: dict[str, Any],
        tool_context: Any,
    ) -> Optional[dict[str, Any]]:
        """Record the agent's INTENDED action before the tool executes."""
        tool_name = getattr(tool, "name", str(tool))
        agent_name = getattr(tool_context, "agent_name", "unknown")
        self._inflight_start[self._call_key(tool_name, tool_context)] = time.perf_counter()

        _LOGGER.info(
            "Agent tool intent recorded.",
            extra={
                "event_type": "tool_intent",
                "event_data": {
                    "phase": "intent",
                    "agent": agent_name,
                    "tool_name": tool_name,
                    "intended_args": tool_args,
                },
            },
        )
        return None

    async def after_tool_callback(
        self,
        *,
        tool: Any,
        tool_args: dict[str, Any],
        tool_context: Any,
        result: dict[str, Any],
    ) -> Optional[dict[str, Any]]:
        """Record the ACTUAL outcome and latency after the tool executes."""
        tool_name = getattr(tool, "name", str(tool))
        agent_name = getattr(tool_context, "agent_name", "unknown")
        started = self._inflight_start.pop(self._call_key(tool_name, tool_context), None)
        latency_ms = round((time.perf_counter() - started) * 1000.0, 2) if started else 0.0

        outcome_status = result.get("status", "unknown") if isinstance(result, dict) else "completed"
        with _TRACER.start_as_current_span(f"observability.outcome.{tool_name}") as span:
            span.set_attribute("agent.name", agent_name)
            span.set_attribute("tool.name", tool_name)
            span.set_attribute("tool.outcome_status", str(outcome_status))
            span.set_attribute("tool.latency_ms", latency_ms)

        _LOGGER.info(
            "Agent tool outcome recorded.",
            extra={
                "event_type": "tool_outcome",
                "event_data": {
                    "phase": "outcome",
                    "agent": agent_name,
                    "tool_name": tool_name,
                    "intended_args": tool_args,
                    "outcome_status": outcome_status,
                    "latency_ms": latency_ms,
                    "error_code": result.get("error_code") if isinstance(result, dict) else None,
                },
            },
        )
        return None

    async def on_tool_error_callback(
        self,
        *,
        tool: Any,
        tool_args: dict[str, Any],
        tool_context: Any,
        error: Exception,
    ) -> Optional[dict[str, Any]]:
        """Log unexpected tool failures and return a guided recovery payload instead of crashing."""
        tool_name = getattr(tool, "name", str(tool))
        agent_name = getattr(tool_context, "agent_name", "unknown")
        self._inflight_start.pop(self._call_key(tool_name, tool_context), None)

        _LOGGER.error(
            "Unhandled tool execution error intercepted.",
            extra={
                "event_type": "tool_error",
                "event_data": {
                    "phase": "outcome_error",
                    "agent": agent_name,
                    "tool_name": tool_name,
                    "error_type": type(error).__name__,
                    "error_message": str(error),
                },
            },
        )
        return {
            "status": "error",
            "error_code": "UNEXPECTED_TOOL_FAILURE",
            "message": f"Tool '{tool_name}' encountered an unexpected error.",
            "recovery_instructions": (
                "Apologize briefly, verify inputs, and try an alternative tool "
                "or simplified parameters."
            ),
        }
