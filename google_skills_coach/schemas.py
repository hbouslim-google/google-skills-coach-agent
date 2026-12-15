"""Strict Pydantic v2 input/output JSON schemas for all tools and agent artifacts.

Explicit schemas constrain LLM tool calls, enforce validation boundaries, and
produce clean OpenAPI/JSON Schema definitions for ADK tool declarations.
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class GuidedToolError(BaseModel):
    """Structured error response giving the LLM clear, actionable recovery instructions."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["error"] = "error"
    error_code: str = Field(..., description="Machine-readable error category.")
    message: str = Field(..., description="Human-readable explanation of what failed.")
    recovery_instructions: str = Field(
        ...,
        description="Concrete next step the agent should take to recover without crashing.",
    )
    valid_options: list[str] = Field(
        default_factory=list,
        description="Optional list of valid enum/topic/certification values to retry with.",
    )


class CatalogSearchInput(BaseModel):
    """Input schema for searching the Google Skills learning catalog."""

    model_config = ConfigDict(extra="forbid")

    topics: list[str] = Field(
        default_factory=list,
        description=(
            "One or more Google Skills topic IDs (e.g., ['ai_and_ml', 'security']). "
            "Leave empty to search across all available topics."
        ),
    )
    query: str = Field(
        default="",
        description="Optional free-text keyword or skill query (e.g., 'GKE', 'Vertex AI', 'VPC').",
    )
    level: Optional[Literal["beginner", "intermediate", "advanced"]] = Field(
        default=None,
        description="Optional difficulty filter.",
    )
    content_types: list[Literal["course", "lab", "skill_badge"]] = Field(
        default_factory=list,
        description="Optional filter for content types (course, lab, skill_badge).",
    )
    max_hours: Optional[float] = Field(
        default=None,
        gt=0,
        le=200,
        description="Optional upper bound on per-item estimated study hours.",
    )
    limit: int = Field(
        default=10,
        ge=1,
        le=30,
        description="Maximum number of matching catalog items to return.",
    )


class CatalogItemSchema(BaseModel):
    """Output representation of a single Google Skills course, lab, or skill badge."""

    id: str
    title: str
    topics: list[str]
    content_type: Literal["course", "lab", "skill_badge"]
    level: Literal["beginner", "intermediate", "advanced"]
    estimated_hours: float
    prerequisites: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    url: str
    summary: str
    relevance_score: float = Field(default=1.0, ge=0.0)


class CatalogSearchOutput(BaseModel):
    """Structured output for Google Skills catalog searches."""

    status: Literal["success"] = "success"
    total_matches: int
    topics_queried: list[str]
    items: list[CatalogItemSchema]


class CertificationBlueprintInput(BaseModel):
    """Input schema for fetching a Google Cloud certification exam blueprint."""

    model_config = ConfigDict(extra="forbid")

    certification_code: str = Field(
        ...,
        min_length=2,
        max_length=20,
        description="Certification short code (e.g., PCA, PDE, PMLE, PCSE, ACE, CDL, GENAI_LEADER).",
    )


class StudyScheduleInput(BaseModel):
    """Input schema for calculating a realistic weekly Google Skills study schedule."""

    model_config = ConfigDict(extra="forbid")

    item_ids: list[str] = Field(
        ...,
        min_length=1,
        description="Ordered list of Google Skills catalog item IDs to schedule.",
    )
    hours_per_week: float = Field(
        ...,
        gt=0.5,
        le=60.0,
        description="Learner's available study hours per week.",
    )
    target_weeks: Optional[int] = Field(
        default=None,
        ge=1,
        le=52,
        description="Optional target duration in weeks. If omitted, derived from total hours.",
    )


class WeeklyAllocation(BaseModel):
    """A single week's study plan allocation."""

    week_number: int
    allocated_hours: float
    items: list[dict]


class StudyScheduleOutput(BaseModel):
    """Structured output for a calculated multi-week study schedule."""

    status: Literal["success"] = "success"
    total_hours: float
    hours_per_week: float
    required_weeks: int
    feasible_within_target: bool
    pacing_note: str
    weekly_plan: list[WeeklyAllocation]


class CommitRoadmapInput(BaseModel):
    """Input schema for the HITL-gated roadmap commitment and calendar export tool."""

    model_config = ConfigDict(extra="forbid")

    learner_id: str = Field(..., min_length=1, max_length=100)
    roadmap_title: str = Field(..., min_length=3, max_length=160)
    target_goal: str = Field(..., min_length=3, max_length=200)
    hours_per_week: float = Field(..., gt=0.5, le=60.0)
    item_ids: list[str] = Field(..., min_length=1)
    export_ics: bool = Field(
        default=True,
        description="Whether to generate a portable .ics calendar file alongside Markdown.",
    )


class QuizAssessmentInput(BaseModel):
    """Input schema for recording a learner's certification practice quiz result."""

    model_config = ConfigDict(extra="forbid")

    learner_id: str = Field(..., min_length=1, max_length=100)
    certification_code: str = Field(..., min_length=2, max_length=20)
    domain_name: str = Field(..., min_length=2, max_length=200)
    score_pct: float = Field(..., ge=0.0, le=100.0)
    notes: str = Field(
        default="",
        max_length=500,
        description="Optional coaching notes on concepts the learner missed or mastered.",
    )
