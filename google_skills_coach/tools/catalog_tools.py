"""Google Skills catalog and certification blueprint tools.

All tools use descriptive verb-noun names, comprehensive docstrings, strict Pydantic
JSON schema validation, and guided error recovery instructions for the LLM.
"""

from __future__ import annotations

from typing import Any, Optional

from pydantic import ValidationError

from google_skills_coach.catalog_store import get_catalog_store
from google_skills_coach.observability.tracing import get_tracer
from google_skills_coach.schemas import (
    CatalogItemSchema,
    CatalogSearchInput,
    CatalogSearchOutput,
    CertificationBlueprintInput,
    GuidedToolError,
)

_TRACER = get_tracer("google_skills_coach.tools.catalog")


def list_available_google_skills_topics() -> dict[str, Any]:
    """List all available Google Skills topics and supported certification tracks.

    Call this tool when a learner wants to browse available Google Skills topics,
    combine multiple study topics, or see which Google Cloud certifications are
    supported for coaching.

    Returns:
        dict: A structured dictionary containing:
            - status (str): "success"
            - platform (str): Official public Google Skills platform reference.
            - catalog_version (str): Version of the loaded catalog.
            - topics (list[dict]): Each topic has `id`, `name`, and `description`.
            - certifications (list[dict]): Supported certification codes, names, levels,
              and recommended preparation hours.
    """
    with _TRACER.start_as_current_span("tool.list_available_google_skills_topics"):
        store = get_catalog_store()
        return {
            "status": "success",
            "platform": store.platform,
            "catalog_version": store.catalog_version,
            "topics": store.list_topics(),
            "certifications": store.list_certifications(),
        }


def search_google_skills_catalog(
    topics: Optional[list[str]] = None,
    query: str = "",
    level: Optional[str] = None,
    content_types: Optional[list[str]] = None,
    max_hours: Optional[float] = None,
    limit: int = 10,
) -> dict[str, Any]:
    """Search the public Google Skills catalog across one or multiple topics.

    Supports multi-topic study plans (for example, combining `ai_and_ml` and `security`),
    difficulty progression, content-type filtering (`course`, `lab`, `skill_badge`),
    and keyword/TF-IDF relevance ranking.

    Args:
        topics: Optional list of one or more Google Skills topic IDs
            (e.g., ["ai_and_ml", "security"]). Omit or pass [] to search all topics.
        query: Optional free-text search query (e.g., "GKE", "BigQuery", "Vertex AI").
        level: Optional difficulty filter: "beginner", "intermediate", or "advanced".
        content_types: Optional list of content types from ["course", "lab", "skill_badge"].
        max_hours: Optional maximum estimated hours per learning item.
        limit: Maximum number of matching items to return (1 to 30, default 10).

    Returns:
        dict: Validated CatalogSearchOutput dict on success, or GuidedToolError dict
        with recovery instructions and valid topic IDs if validation fails.
    """
    with _TRACER.start_as_current_span("tool.search_google_skills_catalog") as span:
        store = get_catalog_store()
        try:
            validated = CatalogSearchInput(
                topics=topics or [],
                query=query,
                level=level,  # type: ignore[arg-type]
                content_types=content_types or [],  # type: ignore[arg-type]
                max_hours=max_hours,
                limit=limit,
            )
        except ValidationError as exc:
            return GuidedToolError(
                error_code="INVALID_SEARCH_PARAMETERS",
                message=f"Catalog search parameters failed schema validation: {exc.errors()}",
                recovery_instructions=(
                    "Fix the invalid argument(s) and retry. Valid levels are "
                    "'beginner', 'intermediate', 'advanced'; valid content_types are "
                    "'course', 'lab', 'skill_badge'."
                ),
                valid_options=sorted(store.topic_ids),
            ).model_dump()

        unknown_topics = [t for t in validated.topics if t.lower() not in store.topic_ids]
        if unknown_topics:
            return GuidedToolError(
                error_code="UNKNOWN_GOOGLE_SKILLS_TOPIC",
                message=f"Unrecognized topic ID(s): {', '.join(unknown_topics)}.",
                recovery_instructions=(
                    "Call list_available_google_skills_topics or retry search_google_skills_catalog "
                    "using one or more valid topic IDs from valid_options."
                ),
                valid_options=sorted(store.topic_ids),
            ).model_dump()

        raw_matches = store.search_items(
            topics=validated.topics,
            query=validated.query,
            level=validated.level,
            content_types=validated.content_types,
            max_hours=validated.max_hours,
            limit=validated.limit,
        )
        span.set_attribute("catalog.matches", len(raw_matches))

        if not raw_matches:
            return GuidedToolError(
                error_code="NO_CATALOG_MATCHES",
                message="No Google Skills items matched all combined filters.",
                recovery_instructions=(
                    "Broaden the search by removing max_hours or level restrictions, "
                    "or use a more general keyword query."
                ),
                valid_options=sorted(store.topic_ids),
            ).model_dump()

        output = CatalogSearchOutput(
            total_matches=len(raw_matches),
            topics_queried=validated.topics or sorted(store.topic_ids),
            items=[CatalogItemSchema(**item) for item in raw_matches],
        )
        return output.model_dump()


def get_certification_exam_blueprint(certification_code: str) -> dict[str, Any]:
    """Retrieve the official public exam blueprint and Google Skills prep items for a certification.

    Args:
        certification_code: Short certification code such as "PCA", "PDE", "PMLE",
            "PCSE", "ACE", "CDL", "GENAI_LEADER", "PCDE", "PCNE", or "PCDBE".

    Returns:
        dict: Structured blueprint containing exam domains, domain weight percentages,
        recommended study hours, public exam guide URL, and mapped Google Skills items.
        Returns GuidedToolError with valid certification codes if not found.
    """
    with _TRACER.start_as_current_span("tool.get_certification_exam_blueprint") as span:
        store = get_catalog_store()
        try:
            validated = CertificationBlueprintInput(certification_code=certification_code)
        except ValidationError as exc:
            return GuidedToolError(
                error_code="INVALID_CERTIFICATION_CODE",
                message=f"Certification code validation failed: {exc.errors()}",
                recovery_instructions=(
                    "Provide a valid short certification code from valid_options and retry."
                ),
                valid_options=sorted(store.certifications.keys()),
            ).model_dump()

        cert = store.get_certification(validated.certification_code)
        if cert is None:
            return GuidedToolError(
                error_code="CERTIFICATION_NOT_FOUND",
                message=f"Certification '{validated.certification_code}' is not in the catalog.",
                recovery_instructions=(
                    "Ask the learner to pick a supported Google Cloud certification from "
                    "valid_options, or build a custom multi-topic roadmap instead."
                ),
                valid_options=sorted(store.certifications.keys()),
            ).model_dump()

        span.set_attribute("certification.code", cert["code"])
        recommended_items = [
            store.get_item(item_id)
            for item_id in cert.get("recommended_item_ids", [])
            if store.get_item(item_id) is not None
        ]
        return {
            "status": "success",
            "certification": {
                "code": cert["code"],
                "name": cert["name"],
                "level": cert["level"],
                "recommended_hours": cert["recommended_hours"],
                "exam_guide_url": cert["exam_guide_url"],
                "domains": cert["domains"],
            },
            "recommended_google_skills_items": recommended_items,
        }
