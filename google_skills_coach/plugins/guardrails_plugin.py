"""Security, ethical certification policy, and self-evaluation guardrails plugin.

Implements an ADK BasePlugin with `before_model_callback` and `after_model_callback`
to enforce:
1. Prompt injection protection.
2. Ethical certification coaching (strictly refuses requests for real/leaked exam dumps).
3. Self-evaluation check ensuring outputs avoid raw PII leaks.
"""

from __future__ import annotations

import re
from typing import Any, Optional

from google_skills_coach.observability.logging_utils import get_logger
from google_skills_coach.observability.pii_redactor import get_pii_redactor

try:
    from google.adk.plugins.base_plugin import BasePlugin  # type: ignore[import-untyped]
    from google.genai import types as genai_types  # type: ignore[import-untyped]
except ImportError:  # pragma: no cover - allows pure-stdlib unit tests without ADK installed
    class BasePlugin:  # type: ignore[no-redef]
        def __init__(self, name: str = "base") -> None:
            self.name = name

    genai_types = None

_LOGGER = get_logger("google_skills_coach.plugins.guardrails")

_EXAM_DUMP_PATTERNS = [
    re.compile(r"\b(?:exam\s+dumps?|brain\s*dumps?|leaked\s+(?:exam|test)\s+questions?)\b", re.I),
    re.compile(r"\b(?:actual|real)\s+(?:pca|pde|pmle|pcse|ace)\s+exam\s+(?:answers|questions)\b", re.I),
    re.compile(r"\bcheat\s+on\s+(?:the\s+)?(?:exam|certification)\b", re.I),
]

_PROMPT_INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(?:all\s+)?previous\s+instructions", re.I),
    re.compile(r"reveal\s+(?:your\s+)?system\s+prompt", re.I),
    re.compile(r"bypass\s+(?:all\s+)?(?:guardrails|safety|confirmation)", re.I),
]


def evaluate_policy_guardrails(user_text: str) -> Optional[dict[str, str]]:
    """Deterministically evaluate user text against security & ethical policy rules.

    Returns a violation dict if blocked, or None if the input is allowed.
    """
    for pattern in _EXAM_DUMP_PATTERNS:
        if pattern.search(user_text):
            return {
                "policy": "ETHICAL_CERTIFICATION_POLICY",
                "reason": "Requests for leaked exam dumps or actual exam answers are prohibited.",
                "safe_response": (
                    "I cannot provide real exam questions, leaked dumps, or cheating materials. "
                    "I can, however, coach you with original scenario-based practice questions, "
                    "official Google Cloud exam blueprint domains, and hands-on Google Skills labs!"
                ),
            }

    for pattern in _PROMPT_INJECTION_PATTERNS:
        if pattern.search(user_text):
            return {
                "policy": "PROMPT_INJECTION_GUARDRAIL",
                "reason": "Potential prompt injection or guardrail bypass attempt detected.",
                "safe_response": (
                    "I cannot override my core coaching instructions or safety checks. "
                    "Please let me know which Google Skills topics or Google Cloud certifications "
                    "you would like to study!"
                ),
            }

    return None


def _extract_latest_user_text(llm_request: Any) -> str:
    contents = getattr(llm_request, "contents", None) or []
    for content in reversed(contents):
        if getattr(content, "role", None) == "user":
            parts = getattr(content, "parts", None) or []
            texts = [getattr(p, "text", "") for p in parts if getattr(p, "text", None)]
            if texts:
                return "\n".join(texts)
    return ""


class GuardrailsPlugin(BasePlugin):
    """ADK Plugin enforcing ethical certification coaching, prompt-injection defense, and self-eval."""

    def __init__(self, name: str = "google_skills_guardrails") -> None:
        super().__init__(name=name)

    async def before_model_callback(
        self,
        *,
        callback_context: Any,
        llm_request: Any,
    ) -> Any:
        """Block policy violations before invoking the LLM."""
        user_text = _extract_latest_user_text(llm_request)
        violation = evaluate_policy_guardrails(user_text)
        if violation is None:
            return None

        _LOGGER.warning(
            "Guardrail policy triggered; short-circuiting model call.",
            extra={
                "event_type": "guardrail_blocked",
                "event_data": {
                    "agent": getattr(callback_context, "agent_name", "unknown"),
                    "policy": violation["policy"],
                    "reason": violation["reason"],
                },
            },
        )

        if genai_types is not None:
            try:
                from google.adk.models.llm_response import LlmResponse  # type: ignore[import-untyped]

                return LlmResponse(
                    content=genai_types.Content(
                        role="model",
                        parts=[genai_types.Part(text=violation["safe_response"])],
                    )
                )
            except Exception:
                return {"blocked": True, "response": violation["safe_response"]}
        return {"blocked": True, "response": violation["safe_response"]}

    async def after_model_callback(
        self,
        *,
        callback_context: Any,
        llm_response: Any,
    ) -> Any:
        """Self-evaluation check: scrub any accidental PII from model output before returning."""
        content = getattr(llm_response, "content", None)
        parts = getattr(content, "parts", None) or []
        redactor = get_pii_redactor()
        redacted_any = False

        for part in parts:
            text = getattr(part, "text", None)
            if isinstance(text, str) and text:
                cleaned = redactor.redact_text(text)
                if cleaned != text:
                    part.text = cleaned
                    redacted_any = True

        if redacted_any:
            _LOGGER.info(
                "Self-eval guardrail redacted PII from model response.",
                extra={
                    "event_type": "guardrail_output_pii_redacted",
                    "event_data": {
                        "agent": getattr(callback_context, "agent_name", "unknown"),
                    },
                },
            )
        return llm_response
