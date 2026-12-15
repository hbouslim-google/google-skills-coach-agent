"""Study schedule calculation and HITL-gated roadmap commitment tools."""

from __future__ import annotations

import math
import uuid
from datetime import date, timedelta
from typing import Any, Optional

from pydantic import ValidationError

from google_skills_coach.catalog_store import get_catalog_store
from google_skills_coach.config import get_config
from google_skills_coach.memory import get_learner_memory
from google_skills_coach.observability.pii_redactor import get_pii_redactor
from google_skills_coach.observability.tracing import get_tracer
from google_skills_coach.schemas import (
    CommitRoadmapInput,
    GuidedToolError,
    StudyScheduleInput,
    StudyScheduleOutput,
    WeeklyAllocation,
)

_TRACER = get_tracer("google_skills_coach.tools.planning")


def calculate_weekly_study_schedule(
    item_ids: list[str],
    hours_per_week: float,
    target_weeks: Optional[int] = None,
) -> dict[str, Any]:
    """Calculate a deterministic week-by-week Google Skills study schedule.

    Packs the requested Google Skills courses, labs, and skill badges into weekly
    study blocks while checking feasibility against the learner's weekly hour budget
    and optional target timeline.

    Args:
        item_ids: Ordered list of Google Skills catalog item IDs (e.g., ["gs-ai-001", "gs-ai-002"]).
        hours_per_week: Available study hours per week (must be between 0.5 and 60).
        target_weeks: Optional target completion timeframe in weeks (1 to 52).

    Returns:
        dict: Validated StudyScheduleOutput dict with weekly allocations and feasibility
        guidance, or GuidedToolError if any item ID or parameter is invalid.
    """
    with _TRACER.start_as_current_span("tool.calculate_weekly_study_schedule"):
        store = get_catalog_store()
        try:
            validated = StudyScheduleInput(
                item_ids=item_ids,
                hours_per_week=hours_per_week,
                target_weeks=target_weeks,
            )
        except ValidationError as exc:
            return GuidedToolError(
                error_code="INVALID_SCHEDULE_PARAMETERS",
                message=f"Schedule parameters failed validation: {exc.errors()}",
                recovery_instructions=(
                    "Ensure item_ids is non-empty, hours_per_week is between 0.5 and 60, "
                    "and target_weeks (if set) is between 1 and 52."
                ),
            ).model_dump()

        resolved_items: list[dict[str, Any]] = []
        missing_ids: list[str] = []
        for item_id in validated.item_ids:
            item = store.get_item(item_id)
            if item is None:
                missing_ids.append(item_id)
            else:
                resolved_items.append(item)

        if missing_ids:
            return GuidedToolError(
                error_code="UNKNOWN_CATALOG_ITEM_IDS",
                message=f"Unknown catalog item ID(s): {', '.join(missing_ids)}.",
                recovery_instructions=(
                    "Call search_google_skills_catalog or get_certification_exam_blueprint "
                    "to retrieve valid item IDs before calling calculate_weekly_study_schedule."
                ),
                valid_options=sorted(store.items_by_id.keys()),
            ).model_dump()

        total_hours = round(sum(float(i["estimated_hours"]) for i in resolved_items), 1)
        required_weeks = max(1, math.ceil(total_hours / validated.hours_per_week))

        weekly_plan: list[WeeklyAllocation] = []
        current_week = 1
        remaining_week_budget = validated.hours_per_week
        current_items: list[dict[str, Any]] = []
        current_allocated = 0.0

        for item in resolved_items:
            hours_left = float(item["estimated_hours"])
            part = 1
            while hours_left > 0:
                if remaining_week_budget <= 0.01:
                    weekly_plan.append(
                        WeeklyAllocation(
                            week_number=current_week,
                            allocated_hours=round(current_allocated, 1),
                            items=current_items,
                        )
                    )
                    current_week += 1
                    remaining_week_budget = validated.hours_per_week
                    current_items = []
                    current_allocated = 0.0

                chunk = min(hours_left, remaining_week_budget)
                label = item["title"] if part == 1 and chunk == hours_left else f"{item['title']} (Part {part})"
                current_items.append(
                    {
                        "id": item["id"],
                        "title": label,
                        "content_type": item["content_type"],
                        "hours": round(chunk, 1),
                        "url": item["url"],
                    }
                )
                current_allocated += chunk
                remaining_week_budget -= chunk
                hours_left = round(hours_left - chunk, 2)
                part += 1

        if current_items:
            weekly_plan.append(
                WeeklyAllocation(
                    week_number=current_week,
                    allocated_hours=round(current_allocated, 1),
                    items=current_items,
                )
            )

        feasible = validated.target_weeks is None or required_weeks <= validated.target_weeks
        if feasible:
            pacing_note = (
                f"Plan fits comfortably in {required_weeks} week(s) at "
                f"{validated.hours_per_week} hrs/week ({total_hours} total hours)."
            )
        else:
            needed_hpw = round(total_hours / max(validated.target_weeks or 1, 1), 1)
            pacing_note = (
                f"Warning: {total_hours} hours exceeds {validated.target_weeks} weeks at "
                f"{validated.hours_per_week} hrs/week. Recommend either increasing to "
                f"~{needed_hpw} hrs/week or extending timeline to {required_weeks} weeks."
            )

        output = StudyScheduleOutput(
            total_hours=total_hours,
            hours_per_week=validated.hours_per_week,
            required_weeks=required_weeks,
            feasible_within_target=feasible,
            pacing_note=pacing_note,
            weekly_plan=weekly_plan,
        )
        return output.model_dump()


def commit_study_roadmap_plan(
    learner_id: str,
    roadmap_title: str,
    target_goal: str,
    hours_per_week: float,
    item_ids: list[str],
    export_ics: bool = True,
) -> dict[str, Any]:
    """Commit an approved learning roadmap to persistent storage and export Markdown/iCal files.

    HIGH-STAKES ACTION (Human-in-the-Loop Gated): This tool persists the learner's
    committed roadmap and generates shareable schedule artifacts (.md and optional .ics).
    ADK requires explicit human confirmation via `FunctionTool(require_confirmation=True)`
    before this tool executes.

    Args:
        learner_id: Pseudonymous learner identifier (any PII is automatically redacted).
        roadmap_title: Concise title for the committed learning roadmap.
        target_goal: Summary of the target certification or multi-topic study goal.
        hours_per_week: Weekly study commitment in hours.
        item_ids: Ordered list of Google Skills catalog item IDs included in the plan.
        export_ics: If True, also writes a portable `.ics` calendar file for study reminders.

    Returns:
        dict: Confirmation payload with roadmap_id, exported file paths, and schedule summary,
        or GuidedToolError if validation fails.
    """
    with _TRACER.start_as_current_span("tool.commit_study_roadmap_plan"):
        try:
            validated = CommitRoadmapInput(
                learner_id=learner_id,
                roadmap_title=roadmap_title,
                target_goal=target_goal,
                hours_per_week=hours_per_week,
                item_ids=item_ids,
                export_ics=export_ics,
            )
        except ValidationError as exc:
            return GuidedToolError(
                error_code="INVALID_ROADMAP_COMMIT_INPUT",
                message=f"Roadmap commitment payload failed validation: {exc.errors()}",
                recovery_instructions="Correct the missing/invalid fields and ask the learner to confirm again.",
            ).model_dump()

        schedule = calculate_weekly_study_schedule(
            item_ids=validated.item_ids,
            hours_per_week=validated.hours_per_week,
        )
        if schedule.get("status") != "success":
            return schedule

        cfg = get_config()
        cfg.ensure_local_directories()
        redactor = get_pii_redactor()
        roadmap_id = f"rm-{uuid.uuid4().hex[:10]}"
        safe_title = redactor.redact_text(validated.roadmap_title)
        safe_goal = redactor.redact_text(validated.target_goal)

        md_path = cfg.roadmap_export_dir / f"{roadmap_id}.md"
        lines = [
            f"# {safe_title}",
            "",
            f"- **Goal:** {safe_goal}",
            f"- **Weekly Commitment:** {validated.hours_per_week} hrs/week",
            f"- **Total Hours:** {schedule['total_hours']} hrs ({schedule['required_weeks']} weeks)",
            "",
            "## Weekly Study Schedule",
        ]
        for week in schedule["weekly_plan"]:
            lines.append(f"\n### Week {week['week_number']} ({week['allocated_hours']} hrs)")
            for item in week["items"]:
                lines.append(
                    f"- [{item['title']}]({item['url']}) — `{item['content_type']}` ({item['hours']} hrs)"
                )
        md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

        ics_path_str = ""
        if validated.export_ics:
            ics_path = cfg.roadmap_export_dir / f"{roadmap_id}.ics"
            start_day = date.today() + timedelta(days=1)
            ics_lines = [
                "BEGIN:VCALENDAR",
                "VERSION:2.0",
                "PRODID:-//Google Skills Coach Agent//EN",
            ]
            for week in schedule["weekly_plan"]:
                event_day = start_day + timedelta(days=(week["week_number"] - 1) * 7)
                summary = f"Google Skills Study - Week {week['week_number']}: {safe_title}"
                desc = ", ".join(item["title"] for item in week["items"])
                ics_lines.extend(
                    [
                        "BEGIN:VEVENT",
                        f"UID:{roadmap_id}-w{week['week_number']}@google-skills-coach",
                        f"DTSTART;VALUE=DATE:{event_day.strftime('%Y%m%d')}",
                        f"SUMMARY:{summary}",
                        f"DESCRIPTION:{desc} ({week['allocated_hours']} hrs)",
                        "END:VEVENT",
                    ]
                )
            ics_lines.append("END:VCALENDAR")
            ics_path.write_text("\n".join(ics_lines) + "\n", encoding="utf-8")
            ics_path_str = str(ics_path)

        memory = get_learner_memory()
        saved = memory.save_committed_roadmap(
            roadmap_id=roadmap_id,
            learner_id=validated.learner_id,
            title=safe_title,
            target_goal=safe_goal,
            hours_per_week=validated.hours_per_week,
            item_ids=validated.item_ids,
            export_path=str(md_path),
        )

        return {
            "status": "success",
            "roadmap_id": saved["roadmap_id"],
            "markdown_export_path": str(md_path),
            "ics_export_path": ics_path_str or None,
            "total_hours": schedule["total_hours"],
            "required_weeks": schedule["required_weeks"],
        }
