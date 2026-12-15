"""Persistent learner memory store and async background memory consolidation.

Stores learner quiz scores, consolidated mastery profiles, and committed study roadmaps
in SQLite (portable locally and swap-ready for managed Postgres/Cloud SQL). All text
persisted to long-term memory passes through the PII redactor first.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from google_skills_coach.config import get_config
from google_skills_coach.observability.logging_utils import get_logger
from google_skills_coach.observability.pii_redactor import get_pii_redactor

_LOGGER = get_logger("google_skills_coach.memory")


class PersistentLearnerMemory:
    """SQLite-backed persistent learner mastery and roadmap memory."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        cfg = get_config()
        self.db_path = db_path or cfg.memory_db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS quiz_assessments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    learner_id TEXT NOT NULL,
                    certification_code TEXT NOT NULL,
                    domain_name TEXT NOT NULL,
                    score_pct REAL NOT NULL,
                    notes TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS consolidated_profiles (
                    learner_id TEXT PRIMARY KEY,
                    strengths_json TEXT NOT NULL,
                    weak_domains_json TEXT NOT NULL,
                    average_score REAL NOT NULL,
                    total_assessments INTEGER NOT NULL,
                    summary TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS committed_roadmaps (
                    roadmap_id TEXT PRIMARY KEY,
                    learner_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    target_goal TEXT NOT NULL,
                    hours_per_week REAL NOT NULL,
                    items_json TEXT NOT NULL,
                    export_path TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    def record_quiz_assessment(
        self,
        *,
        learner_id: str,
        certification_code: str,
        domain_name: str,
        score_pct: float,
        notes: str = "",
    ) -> dict[str, Any]:
        """Persist a PII-scrubbed quiz assessment row."""
        redactor = get_pii_redactor()
        clean_learner_id = redactor.redact_text(learner_id)
        clean_notes = redactor.redact_text(notes)
        now = datetime.now(timezone.utc).isoformat()

        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO quiz_assessments
                    (learner_id, certification_code, domain_name, score_pct, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (clean_learner_id, certification_code.upper(), domain_name, score_pct, clean_notes, now),
            )
            assessment_id = cursor.lastrowid

        return {
            "assessment_id": assessment_id,
            "learner_id": clean_learner_id,
            "certification_code": certification_code.upper(),
            "domain_name": domain_name,
            "score_pct": score_pct,
            "recorded_at": now,
        }

    def consolidate_learner_profile(self, learner_id: str) -> dict[str, Any]:
        """Recompute strengths, weak domains, and readiness summary from persisted assessments."""
        redactor = get_pii_redactor()
        clean_learner_id = redactor.redact_text(learner_id)

        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT certification_code, domain_name, score_pct
                FROM quiz_assessments
                WHERE learner_id = ?
                ORDER BY created_at ASC
                """,
                (clean_learner_id,),
            ).fetchall()

            if not rows:
                return {
                    "learner_id": clean_learner_id,
                    "strengths": [],
                    "weak_domains": [],
                    "average_score": 0.0,
                    "total_assessments": 0,
                    "summary": "No quiz assessments recorded yet.",
                }

            domain_scores: dict[str, list[float]] = {}
            all_scores: list[float] = []
            for row in rows:
                key = f"{row['certification_code']}: {row['domain_name']}"
                score = float(row["score_pct"])
                domain_scores.setdefault(key, []).append(score)
                all_scores.append(score)

            strengths = [
                domain for domain, scores in domain_scores.items() if (sum(scores) / len(scores)) >= 80.0
            ]
            weak_domains = [
                domain for domain, scores in domain_scores.items() if (sum(scores) / len(scores)) < 70.0
            ]
            avg_score = round(sum(all_scores) / len(all_scores), 1)
            summary = (
                f"Average score {avg_score}% across {len(all_scores)} assessments. "
                f"Strengths: {', '.join(strengths) or 'building baseline'}. "
                f"Focus areas: {', '.join(weak_domains) or 'none below 70%'}."
            )
            now = datetime.now(timezone.utc).isoformat()

            conn.execute(
                """
                INSERT INTO consolidated_profiles
                    (learner_id, strengths_json, weak_domains_json, average_score,
                     total_assessments, summary, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(learner_id) DO UPDATE SET
                    strengths_json = excluded.strengths_json,
                    weak_domains_json = excluded.weak_domains_json,
                    average_score = excluded.average_score,
                    total_assessments = excluded.total_assessments,
                    summary = excluded.summary,
                    updated_at = excluded.updated_at
                """,
                (
                    clean_learner_id,
                    json.dumps(strengths),
                    json.dumps(weak_domains),
                    avg_score,
                    len(all_scores),
                    summary,
                    now,
                ),
            )

        return {
            "learner_id": clean_learner_id,
            "strengths": strengths,
            "weak_domains": weak_domains,
            "average_score": avg_score,
            "total_assessments": len(all_scores),
            "summary": summary,
            "updated_at": now,
        }

    def get_consolidated_profile(self, learner_id: str) -> dict[str, Any]:
        """Retrieve a learner's consolidated mastery profile (computing if needed)."""
        redactor = get_pii_redactor()
        clean_learner_id = redactor.redact_text(learner_id)

        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM consolidated_profiles WHERE learner_id = ?",
                (clean_learner_id,),
            ).fetchone()

        if row is None:
            return self.consolidate_learner_profile(clean_learner_id)

        return {
            "learner_id": row["learner_id"],
            "strengths": json.loads(row["strengths_json"]),
            "weak_domains": json.loads(row["weak_domains_json"]),
            "average_score": float(row["average_score"]),
            "total_assessments": int(row["total_assessments"]),
            "summary": row["summary"],
            "updated_at": row["updated_at"],
        }

    def save_committed_roadmap(
        self,
        *,
        roadmap_id: str,
        learner_id: str,
        title: str,
        target_goal: str,
        hours_per_week: float,
        item_ids: list[str],
        export_path: str,
    ) -> dict[str, Any]:
        """Persist a human-approved learning roadmap."""
        redactor = get_pii_redactor()
        clean_learner_id = redactor.redact_text(learner_id)
        clean_title = redactor.redact_text(title)
        clean_goal = redactor.redact_text(target_goal)
        now = datetime.now(timezone.utc).isoformat()

        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO committed_roadmaps
                    (roadmap_id, learner_id, title, target_goal, hours_per_week,
                     items_json, export_path, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    roadmap_id,
                    clean_learner_id,
                    clean_title,
                    clean_goal,
                    hours_per_week,
                    json.dumps(item_ids),
                    export_path,
                    now,
                ),
            )
        return {
            "roadmap_id": roadmap_id,
            "learner_id": clean_learner_id,
            "title": clean_title,
            "export_path": export_path,
            "created_at": now,
        }


class AsyncMemoryConsolidator:
    """Runs memory consolidation asynchronously so chat responses are never blocked."""

    def __init__(self, memory_store: Optional[PersistentLearnerMemory] = None) -> None:
        self._memory = memory_store or get_learner_memory()
        self._pending_tasks: set[asyncio.Task[Any]] = set()

    async def _run_consolidation(self, learner_id: str) -> dict[str, Any]:
        result = await asyncio.to_thread(self._memory.consolidate_learner_profile, learner_id)
        _LOGGER.info(
            "Async learner memory consolidation completed.",
            extra={
                "event_type": "async_memory_consolidated",
                "event_data": {
                    "learner_id": result["learner_id"],
                    "total_assessments": result["total_assessments"],
                    "average_score": result["average_score"],
                },
            },
        )
        return result

    def schedule_consolidation(self, learner_id: str) -> Optional[asyncio.Task[Any]]:
        """Schedule non-blocking background consolidation when an event loop is running."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            # Synchronous fallback for CLI/unit contexts without an active event loop.
            self._memory.consolidate_learner_profile(learner_id)
            return None

        task = loop.create_task(self._run_consolidation(learner_id))
        self._pending_tasks.add(task)
        task.add_done_callback(self._pending_tasks.discard)
        return task

    async def flush(self) -> None:
        """Await all pending background consolidation tasks (useful in tests/shutdown)."""
        if self._pending_tasks:
            await asyncio.gather(*list(self._pending_tasks), return_exceptions=True)


_MEMORY: Optional[PersistentLearnerMemory] = None
_CONSOLIDATOR: Optional[AsyncMemoryConsolidator] = None


def get_learner_memory() -> PersistentLearnerMemory:
    global _MEMORY
    if _MEMORY is None:
        _MEMORY = PersistentLearnerMemory()
    return _MEMORY


def get_memory_consolidator() -> AsyncMemoryConsolidator:
    global _CONSOLIDATOR
    if _CONSOLIDATOR is None:
        _CONSOLIDATOR = AsyncMemoryConsolidator(get_learner_memory())
    return _CONSOLIDATOR
