"""Unit tests for the extensible Google Skills catalog store and tool contracts."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from google_skills_coach.catalog_store import GoogleSkillsCatalogStore

try:
    import pydantic  # noqa: F401

    HAS_PYDANTIC = True
except ImportError:
    HAS_PYDANTIC = False


class TestCatalogStore(unittest.TestCase):
    """Tests for multi-topic catalog discovery and TF-IDF ranking (stdlib-compatible)."""

    def setUp(self) -> None:
        self.store = GoogleSkillsCatalogStore()

    def test_lists_full_google_skills_taxonomy(self) -> None:
        topics = self.store.list_topics()
        topic_ids = {t["id"] for t in topics}
        self.assertGreaterEqual(len(topics), 10)
        self.assertTrue({"ai_and_ml", "security", "infrastructure", "data_engineering"}.issubset(topic_ids))

    def test_multi_topic_search_returns_combined_results(self) -> None:
        results = self.store.search_items(topics=["ai_and_ml", "security"], limit=20)
        self.assertGreater(len(results), 0)
        returned_topics = {t for item in results for t in item["topics"]}
        self.assertIn("ai_and_ml", returned_topics)
        self.assertIn("security", returned_topics)

    def test_keyword_query_ranks_relevant_items(self) -> None:
        results = self.store.search_items(query="BigQuery Dataflow", limit=5)
        self.assertGreater(len(results), 0)
        top_titles = " ".join(item["title"] for item in results[:2])
        self.assertTrue("BigQuery" in top_titles or "Dataflow" in top_titles)

    def test_certification_blueprint_lookup(self) -> None:
        pca = self.store.get_certification("pca")
        self.assertIsNotNone(pca)
        assert pca is not None
        self.assertEqual(pca["code"], "PCA")
        self.assertGreater(len(pca["domains"]), 0)


@unittest.skipUnless(HAS_PYDANTIC, "pydantic required for schema-validated tool tests")
class TestSchemaValidatedTools(unittest.TestCase):
    """Tests for Pydantic tool schemas, guided error recovery, and HITL roadmap export."""

    def test_unknown_topic_returns_guided_recovery_error(self) -> None:
        from google_skills_coach.tools.catalog_tools import search_google_skills_catalog

        result = search_google_skills_catalog(topics=["nonexistent_topic_xyz"])
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["error_code"], "UNKNOWN_GOOGLE_SKILLS_TOPIC")
        self.assertIn("valid_options", result)
        self.assertIn("ai_and_ml", result["valid_options"])

    def test_unknown_certification_returns_guided_recovery_error(self) -> None:
        from google_skills_coach.tools.catalog_tools import get_certification_exam_blueprint

        result = get_certification_exam_blueprint("INVALID_CERT")
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["error_code"], "CERTIFICATION_NOT_FOUND")
        self.assertIn("PCA", result["valid_options"])

    def test_calculate_weekly_study_schedule_flags_infeasible_timeline(self) -> None:
        from google_skills_coach.tools.planning_tools import calculate_weekly_study_schedule

        result = calculate_weekly_study_schedule(
            item_ids=["gs-inf-001", "gs-inf-002", "gs-inf-004"],
            hours_per_week=4.0,
            target_weeks=2,
        )
        self.assertEqual(result["status"], "success")
        self.assertFalse(result["feasible_within_target"])
        self.assertIn("Warning:", result["pacing_note"])

    def test_commit_study_roadmap_exports_markdown_and_ics(self) -> None:
        from google_skills_coach.config import AgentConfig
        from google_skills_coach.memory import PersistentLearnerMemory
        from google_skills_coach.tools.planning_tools import commit_study_roadmap_plan

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            test_cfg = AgentConfig(
                memory_db_path=tmp / "memory.db",
                roadmap_export_dir=tmp / "exports",
            )
            test_memory = PersistentLearnerMemory(db_path=tmp / "memory.db")
            with (
                patch("google_skills_coach.tools.planning_tools.get_config", return_value=test_cfg),
                patch("google_skills_coach.tools.planning_tools.get_learner_memory", return_value=test_memory),
            ):
                result = commit_study_roadmap_plan(
                    learner_id="alex@example.com",
                    roadmap_title="AI + Security 4-Week Plan",
                    target_goal="Combine AI & ML with Cloud Security",
                    hours_per_week=6.0,
                    item_ids=["gs-ai-001", "gs-sec-001"],
                    export_ics=True,
                )
                self.assertEqual(result["status"], "success")
                self.assertTrue(Path(result["markdown_export_path"]).exists())
                self.assertTrue(Path(result["ics_export_path"]).exists())


if __name__ == "__main__":
    unittest.main()
