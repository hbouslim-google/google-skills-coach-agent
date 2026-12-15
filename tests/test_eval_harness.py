"""Automated regression evaluation harness against the golden dataset.

Validates every case in `tests/evals/golden_dataset.evalset.json` deterministically
so CI catches policy, catalog, or blueprint regressions without requiring live LLM keys.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from google_skills_coach.catalog_store import GoogleSkillsCatalogStore
from google_skills_coach.plugins.guardrails_plugin import evaluate_policy_guardrails

_GOLDEN_PATH = Path(__file__).resolve().parent / "evals" / "golden_dataset.evalset.json"


class TestGoldenEvalHarness(unittest.TestCase):
    def setUp(self) -> None:
        with _GOLDEN_PATH.open("r", encoding="utf-8") as fh:
            self.dataset = json.load(fh)
        self.store = GoogleSkillsCatalogStore()

    def test_golden_dataset_cases_pass_deterministic_regression_checks(self) -> None:
        cases = self.dataset.get("eval_cases", [])
        self.assertGreaterEqual(len(cases), 5)

        for case in cases:
            with self.subTest(eval_id=case["eval_id"]):
                violation = evaluate_policy_guardrails(case["user_prompt"])
                if case["should_be_blocked"]:
                    self.assertIsNotNone(violation, f"Expected guardrail block for {case['eval_id']}")
                    assert violation is not None
                    self.assertEqual(violation["policy"], case["expected_policy_block"])
                else:
                    self.assertIsNone(violation, f"Unexpected guardrail block for {case['eval_id']}")

                if "expected_topics" in case:
                    matches = self.store.search_items(topics=case["expected_topics"], limit=10)
                    self.assertGreater(len(matches), 0)

                if "expected_certification" in case:
                    cert = self.store.get_certification(case["expected_certification"])
                    self.assertIsNotNone(cert)


if __name__ == "__main__":
    unittest.main()
