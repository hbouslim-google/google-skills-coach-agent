"""Certification coaching and learner mastery tracking tools."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from google_skills_coach.catalog_store import get_catalog_store
from google_skills_coach.memory import get_learner_memory, get_memory_consolidator
from google_skills_coach.observability.tracing import get_tracer
from google_skills_coach.schemas import GuidedToolError, QuizAssessmentInput

_TRACER = get_tracer("google_skills_coach.tools.coaching")


def record_learner_quiz_assessment(
    learner_id: str,
    certification_code: str,
    domain_name: str,
    score_pct: float,
    notes: str = "",
) -> dict[str, Any]:
    """Record a learner's certification practice quiz score and trigger async memory consolidation.

    Persists the PII-scrubbed assessment to long-term storage and schedules a non-blocking
    background consolidation task so the learner's mastery profile stays up to date
    without adding latency to the conversation.

    Args:
        learner_id: Pseudonymous learner identifier.
        certification_code: Certification code (e.g., "PCA", "PDE", "PCSE", "PMLE", "ACE").
        domain_name: Exam domain name being evaluated.
        score_pct: Percentage score from 0.0 to 100.0.
        notes: Optional coaching notes on concepts missed or mastered.

    Returns:
        dict: Recorded assessment summary and async consolidation status, or GuidedToolError.
    """
    with _TRACER.start_as_current_span("tool.record_learner_quiz_assessment"):
        store = get_catalog_store()
        try:
            validated = QuizAssessmentInput(
                learner_id=learner_id,
                certification_code=certification_code,
                domain_name=domain_name,
                score_pct=score_pct,
                notes=notes,
            )
        except ValidationError as exc:
            return GuidedToolError(
                error_code="INVALID_QUIZ_ASSESSMENT",
                message=f"Quiz assessment parameters failed validation: {exc.errors()}",
                recovery_instructions=(
                    "Provide a valid learner_id, certification_code, domain_name, and "
                    "score_pct between 0 and 100."
                ),
                valid_options=sorted(store.certifications.keys()),
            ).model_dump()

        if store.get_certification(validated.certification_code) is None:
            return GuidedToolError(
                error_code="UNKNOWN_CERTIFICATION_FOR_QUIZ",
                message=f"Certification '{validated.certification_code}' is not recognized.",
                recovery_instructions="Use one of the valid certification codes in valid_options.",
                valid_options=sorted(store.certifications.keys()),
            ).model_dump()

        memory = get_learner_memory()
        recorded = memory.record_quiz_assessment(
            learner_id=validated.learner_id,
            certification_code=validated.certification_code,
            domain_name=validated.domain_name,
            score_pct=validated.score_pct,
            notes=validated.notes,
        )

        # Schedule non-blocking background memory consolidation
        consolidator = get_memory_consolidator()
        task = consolidator.schedule_consolidation(validated.learner_id)

        return {
            "status": "success",
            "assessment": recorded,
            "async_consolidation_scheduled": task is not None,
        }


def get_learner_mastery_profile(learner_id: str) -> dict[str, Any]:
    """Retrieve a learner's consolidated strengths, weak exam domains, and readiness summary.

    Args:
        learner_id: Pseudonymous learner identifier.

    Returns:
        dict: Consolidated profile showing strengths (>=80%), weak domains (<70%),
        overall average score, and coaching summary.
    """
    with _TRACER.start_as_current_span("tool.get_learner_mastery_profile"):
        if not learner_id or not learner_id.strip():
            return GuidedToolError(
                error_code="MISSING_LEARNER_ID",
                message="learner_id cannot be empty.",
                recovery_instructions="Ask the user for a pseudonymous handle (e.g., 'learner-01') and retry.",
            ).model_dump()

        memory = get_learner_memory()
        profile = memory.get_consolidated_profile(learner_id.strip())
        return {"status": "success", "profile": profile}
