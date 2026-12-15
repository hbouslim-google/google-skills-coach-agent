"""Structured JSON logging with automatic PII redaction and OTel trace correlation."""

from __future__ import annotations

import json
import logging
import os
import sys
from datetime import datetime, timezone
from typing import Any

from google_skills_coach.observability.pii_redactor import get_pii_redactor


class StructuredJSONFormatter(logging.Formatter):
    """Formats log records as single-line JSON compatible with Cloud Logging."""

    def format(self, record: logging.LogRecord) -> str:
        redactor = get_pii_redactor()
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "severity": record.levelname,
            "logger": record.name,
            "message": redactor.redact_text(record.getMessage()),
        }

        # Attach structured extra fields if provided via `extra={"event_data": {...}}`
        event_data = getattr(record, "event_data", None)
        if isinstance(event_data, dict):
            payload["event_data"] = redactor.redact_payload(event_data)

        event_type = getattr(record, "event_type", None)
        if event_type:
            payload["event_type"] = str(event_type)

        # Attach active OpenTelemetry trace/span IDs if available
        try:
            from opentelemetry import trace  # type: ignore[import-untyped]

            span = trace.get_current_span()
            span_ctx = span.get_span_context() if span else None
            if span_ctx and span_ctx.is_valid:
                payload["trace_id"] = format(span_ctx.trace_id, "032x")
                payload["span_id"] = format(span_ctx.span_id, "016x")
        except Exception:
            pass

        if record.exc_info:
            payload["exception"] = redactor.redact_text(self.formatException(record.exc_info))

        return json.dumps(payload, default=str)


def get_logger(name: str = "google_skills_coach") -> logging.Logger:
    """Return a logger configured with structured JSON output and PII redaction."""
    logger = logging.getLogger(name)
    level_name = os.getenv("LOG_LEVEL", "INFO").upper()
    logger.setLevel(getattr(logging, level_name, logging.INFO))

    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(StructuredJSONFormatter())
        logger.addHandler(handler)
        logger.propagate = False

    return logger
