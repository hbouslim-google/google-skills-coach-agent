"""Multi-agent ADK orchestration for Google Skills Learning Roadmap & Certification Coach.

Architecture:
- Coordinator (`root_agent`, Gemini Flash) routes learner requests:
  1. `roadmap_pipeline_agent` (SequentialAgent):
     a. `research_parallel_agent` (ParallelAgent, Gemini Flash):
        - `catalog_curator_agent`: Multi-topic Google Skills search
        - `exam_blueprint_agent`: Official certification domain lookup
     b. `roadmap_architect_agent` (Gemini Pro):
        - Prerequisite sequencing, deterministic scheduling, and HITL-gated roadmap export
  2. `certification_coach_agent` (Gemini Pro):
     - Adaptive scenario quizzing, weak-domain memory recall, and async mastery consolidation

Configured with ADK `App`:
- `DatabaseSessionService` for persistent multi-turn session state
- `EventsCompactionConfig` for automatic context/history compaction
- `GuardrailsPlugin` + `ObservabilityPlugin` for policy enforcement & Intent-vs-Outcome tracing
"""

from __future__ import annotations

from google.adk.agents import LlmAgent, ParallelAgent, SequentialAgent
from google.adk.apps import App, EventsCompactionConfig
from google.adk.runners import Runner
from google.adk.sessions import DatabaseSessionService
from google.adk.tools import FunctionTool

from google_skills_coach.config import AgentConfig, get_config
from google_skills_coach.observability.tracing import init_tracing
from google_skills_coach.plugins.guardrails_plugin import GuardrailsPlugin
from google_skills_coach.plugins.observability_plugin import ObservabilityPlugin
from google_skills_coach.prompts import (
    CATALOG_CURATOR_INSTRUCTION,
    CERTIFICATION_COACH_INSTRUCTION,
    COORDINATOR_INSTRUCTION,
    EXAM_BLUEPRINT_INSTRUCTION,
    ROADMAP_ARCHITECT_INSTRUCTION,
)
from google_skills_coach.tools import (
    calculate_weekly_study_schedule,
    commit_study_roadmap_plan,
    get_certification_exam_blueprint,
    get_learner_mastery_profile,
    list_available_google_skills_topics,
    record_learner_quiz_assessment,
    search_google_skills_catalog,
)


def build_agent_system(config: AgentConfig | None = None) -> tuple[LlmAgent, App, DatabaseSessionService]:
    """Construct the multi-agent hierarchy, persistent session service, and ADK App."""
    cfg = config or get_config()
    cfg.ensure_local_directories()
    cfg.bootstrap_api_key_if_needed()

    init_tracing(
        service_name=cfg.otel_service_name,
        enable_cloud_trace=cfg.enable_cloud_trace,
        otlp_endpoint=cfg.otlp_endpoint,
    )

    # Human-in-the-Loop (HITL) gated tool: ADK pauses execution and requests
    # explicit human confirmation before committing/exporting a roadmap.
    hitl_commit_roadmap_tool = FunctionTool(
        commit_study_roadmap_plan,
        require_confirmation=True,
    )

    # --- Parallel Research Sub-Agents (Fast Model Routing: Gemini Flash) ---
    catalog_curator_agent = LlmAgent(
        name="catalog_curator_agent",
        model=cfg.model_fast,
        description="Searches public Google Skills courses, labs, and skill badges across one or multiple topics.",
        instruction=CATALOG_CURATOR_INSTRUCTION,
        tools=[
            list_available_google_skills_topics,
            search_google_skills_catalog,
        ],
        output_key="curated_catalog_items",
    )

    exam_blueprint_agent = LlmAgent(
        name="exam_blueprint_agent",
        model=cfg.model_fast,
        description="Fetches official public Google Cloud certification exam domains and weightings.",
        instruction=EXAM_BLUEPRINT_INSTRUCTION,
        tools=[get_certification_exam_blueprint],
        output_key="certification_blueprint",
    )

    research_parallel_agent = ParallelAgent(
        name="research_parallel_agent",
        description="Runs Google Skills catalog search and certification blueprint lookup concurrently.",
        sub_agents=[catalog_curator_agent, exam_blueprint_agent],
    )

    # --- Deep Planning Sub-Agent (Complex Reasoning Model Routing: Gemini Pro) ---
    roadmap_architect_agent = LlmAgent(
        name="roadmap_architect_agent",
        model=cfg.model_pro,
        description=(
            "Sequences prerequisites, calculates realistic weekly study schedules, "
            "and commits/exports approved Google Skills roadmaps."
        ),
        instruction=ROADMAP_ARCHITECT_INSTRUCTION,
        tools=[
            calculate_weekly_study_schedule,
            hitl_commit_roadmap_tool,
        ],
        output_key="generated_roadmap",
    )

    roadmap_pipeline_agent = SequentialAgent(
        name="roadmap_pipeline_agent",
        description=(
            "End-to-end learning roadmap builder: runs parallel Google Skills & blueprint "
            "research, then architects a sequenced weekly study plan."
        ),
        sub_agents=[research_parallel_agent, roadmap_architect_agent],
    )

    # --- Adaptive Certification Coach Sub-Agent (Gemini Pro) ---
    certification_coach_agent = LlmAgent(
        name="certification_coach_agent",
        model=cfg.model_pro,
        description=(
            "Coaches learners for Google Cloud certifications using original scenario quizzes, "
            "weak-domain recall, and async mastery consolidation."
        ),
        instruction=CERTIFICATION_COACH_INSTRUCTION,
        tools=[
            get_certification_exam_blueprint,
            get_learner_mastery_profile,
            record_learner_quiz_assessment,
            search_google_skills_catalog,
        ],
    )

    # --- Root Coordinator Agent (Fast Routing: Gemini Flash) ---
    coordinator = LlmAgent(
        name="google_skills_coach_coordinator",
        model=cfg.model_fast,
        description=(
            "Entry-point coordinator for browsing Google Skills topics, building single or "
            "multi-topic learning roadmaps, and certification coaching."
        ),
        instruction=COORDINATOR_INSTRUCTION,
        tools=[
            list_available_google_skills_topics,
            get_learner_mastery_profile,
        ],
        sub_agents=[
            roadmap_pipeline_agent,
            certification_coach_agent,
        ],
    )

    # --- Persistent Session State & Context Compaction ---
    session_service = DatabaseSessionService(db_url=cfg.session_db_url)
    compaction_config = EventsCompactionConfig(
        compaction_interval=cfg.compaction_interval,
        overlap_size=cfg.compaction_overlap_size,
        token_threshold=cfg.compaction_token_threshold,
    )

    adk_app = App(
        name=cfg.app_name,
        root_agent=coordinator,
        events_compaction_config=compaction_config,
        plugins=[
            GuardrailsPlugin(),
            ObservabilityPlugin(),
        ],
    )
    return coordinator, adk_app, session_service


root_agent, app, session_service = build_agent_system()


def create_runner() -> Runner:
    """Create a production-ready ADK Runner backed by the configured DatabaseSessionService."""
    return Runner(
        app=app,
        session_service=session_service,
    )
