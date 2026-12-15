"""Active PII redaction pipeline for logging and persistent memory storage.

Supports Google Cloud Sensitive Data Protection (DLP API) when deployed on GCP
(`PII_REDACTION_BACKEND=gcp_dlp`) with an automatic deterministic regex fallback
for zero-dependency local and CI environments.
"""

from __future__ import annotations

import os
import re
from typing import Any, Optional

_EMAIL_PATTERN = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_PATTERN = re.compile(
    r"(?<!\w)(?:\+?\d{1,3}[\s.-]?)?(?:\(\d{2,4}\)|\d{2,4})[\s.-]?\d{3,4}[\s.-]?\d{3,4}(?!\w)"
)
_SSN_PATTERN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_CREDIT_CARD_PATTERN = re.compile(r"\b(?:\d[ -]*?){13,16}\b")
_API_KEY_PATTERN = re.compile(r"\b(?:AIza[0-9A-Za-z_-]{20,}|sk-[A-Za-z0-9]{20,})\b")

_SENSITIVE_KEY_NAMES = {
    "email",
    "phone",
    "phone_number",
    "api_key",
    "token",
    "password",
    "secret",
    "ssn",
    "credit_card",
}


class PIIRedactor:
    """Scrubs PII and secrets from text and nested JSON-like structures."""

    def __init__(
        self,
        backend: Optional[str] = None,
        gcp_project: Optional[str] = None,
    ) -> None:
        self.backend = (backend or os.getenv("PII_REDACTION_BACKEND", "regex")).strip().lower()
        self.gcp_project = gcp_project or os.getenv("GOOGLE_CLOUD_PROJECT")
        self._dlp_client: Any = None

        if self.backend == "gcp_dlp" and self.gcp_project:
            try:
                from google.cloud import dlp_v2  # type: ignore[import-untyped]

                self._dlp_client = dlp_v2.DlpServiceClient()
            except Exception:
                # Gracefully fall back to regex scrubbing if DLP SDK/credentials are absent.
                self._dlp_client = None

    def redact_text(self, text: str) -> str:
        """Scrub PII from a single string using DLP (if configured) plus regex defense-in-depth."""
        if not text:
            return text

        scrubbed = text
        if self._dlp_client is not None and self.gcp_project:
            scrubbed = self._redact_with_cloud_dlp(scrubbed)

        # Always apply regex pass as defense-in-depth (and primary local backend).
        scrubbed = _API_KEY_PATTERN.sub("[REDACTED_API_KEY]", scrubbed)
        scrubbed = _EMAIL_PATTERN.sub("[REDACTED_EMAIL]", scrubbed)
        scrubbed = _SSN_PATTERN.sub("[REDACTED_SSN]", scrubbed)
        scrubbed = _CREDIT_CARD_PATTERN.sub("[REDACTED_CARD]", scrubbed)
        scrubbed = _PHONE_PATTERN.sub("[REDACTED_PHONE]", scrubbed)
        return scrubbed

    def _redact_with_cloud_dlp(self, text: str) -> str:
        """Invoke Google Cloud Sensitive Data Protection (DLP) deidentify_content."""
        parent = f"projects/{self.gcp_project}"
        inspect_config = {
            "info_types": [
                {"name": "EMAIL_ADDRESS"},
                {"name": "PHONE_NUMBER"},
                {"name": "PERSON_NAME"},
                {"name": "CREDIT_CARD_NUMBER"},
                {"name": "US_SOCIAL_SECURITY_NUMBER"},
            ]
        }
        deidentify_config = {
            "info_type_transformations": {
                "transformations": [
                    {
                        "primitive_transformation": {
                            "replace_with_info_type_config": {}
                        }
                    }
                ]
            }
        }
        try:
            response = self._dlp_client.deidentify_content(
                request={
                    "parent": parent,
                    "deidentify_config": deidentify_config,
                    "inspect_config": inspect_config,
                    "item": {"value": text},
                }
            )
            return response.item.value
        except Exception:
            return text

    def redact_payload(self, value: Any) -> Any:
        """Recursively scrub PII from dicts, lists, tuples, and strings."""
        if isinstance(value, str):
            return self.redact_text(value)
        if isinstance(value, dict):
            redacted: dict[str, Any] = {}
            for key, item in value.items():
                if str(key).lower() in _SENSITIVE_KEY_NAMES:
                    redacted[str(key)] = "[REDACTED_FIELD]"
                else:
                    redacted[str(key)] = self.redact_payload(item)
            return redacted
        if isinstance(value, list):
            return [self.redact_payload(item) for item in value]
        if isinstance(value, tuple):
            return tuple(self.redact_payload(item) for item in value)
        return value


_REDACTOR: Optional[PIIRedactor] = None


def get_pii_redactor() -> PIIRedactor:
    """Return a shared PIIRedactor instance."""
    global _REDACTOR
    if _REDACTOR is None:
        _REDACTOR = PIIRedactor()
    return _REDACTOR
