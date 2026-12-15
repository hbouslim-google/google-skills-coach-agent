"""Unit tests for PII redaction, structured JSON logging, and Intent-vs-Outcome observability."""

from __future__ import annotations

import json
import logging
import unittest
from types import SimpleNamespace

from google_skills_coach.observability.logging_utils import StructuredJSONFormatter
from google_skills_coach.observability.pii_redactor import PIIRedactor
from google_skills_coach.plugins.observability_plugin import ObservabilityPlugin


class TestPIIRedactionAndLogging(unittest.TestCase):
    def test_redacts_email_phone_and_api_key(self) -> None:
        redactor = PIIRedactor(backend="regex")
        raw = "Contact jane.doe@example.com or +1-415-555-0199 with key AIzaSyDummyKeyValue1234567890"
        cleaned = redactor.redact_text(raw)
        self.assertNotIn("jane.doe@example.com", cleaned)
        self.assertNotIn("555-0199", cleaned)
        self.assertNotIn("AIzaSyDummyKeyValue1234567890", cleaned)
        self.assertIn("[REDACTED_EMAIL]", cleaned)
        self.assertIn("[REDACTED_PHONE]", cleaned)
        self.assertIn("[REDACTED_API_KEY]", cleaned)

    def test_structured_json_formatter_scrubs_event_data(self) -> None:
        formatter = StructuredJSONFormatter()
        record = logging.LogRecord(
            name="test.logger",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="User alice@example.com started planning",
            args=(),
            exc_info=None,
        )
        record.event_type = "tool_intent"
        record.event_data = {"email": "alice@example.com", "topic": "ai_and_ml"}

        formatted = formatter.format(record)
        parsed = json.loads(formatted)
        self.assertEqual(parsed["severity"], "INFO")
        self.assertEqual(parsed["event_type"], "tool_intent")
        self.assertNotIn("alice@example.com", parsed["message"])
        self.assertEqual(parsed["event_data"]["email"], "[REDACTED_FIELD]")
        self.assertEqual(parsed["event_data"]["topic"], "ai_and_ml")


class TestObservabilityPlugin(unittest.IsolatedAsyncioTestCase):
    async def test_records_intent_before_tool_and_outcome_after_tool(self) -> None:
        plugin = ObservabilityPlugin()
        fake_tool = SimpleNamespace(name="search_google_skills_catalog")
        fake_ctx = SimpleNamespace(invocation_id="inv-1", agent_name="catalog_curator_agent")

        with self.assertLogs("google_skills_coach.plugins.observability", level="INFO") as logs:
            await plugin.before_tool_callback(
                tool=fake_tool,
                tool_args={"topics": ["ai_and_ml"]},
                tool_context=fake_ctx,
            )
            await plugin.after_tool_callback(
                tool=fake_tool,
                tool_args={"topics": ["ai_and_ml"]},
                tool_context=fake_ctx,
                result={"status": "success", "total_matches": 5},
            )

        joined = "\n".join(logs.output)
        self.assertIn("Agent tool intent recorded.", joined)
        self.assertIn("Agent tool outcome recorded.", joined)


if __name__ == "__main__":
    unittest.main()
