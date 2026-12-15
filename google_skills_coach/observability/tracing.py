"""Distributed tracing setup via OpenTelemetry.

Automatically exports spans to:
1. Google Cloud Trace when `ENABLE_CLOUD_TRACE=TRUE`
2. Any OTLP endpoint (Jaeger, Grafana Tempo, Datadog, etc.) when `OTEL_EXPORTER_OTLP_ENDPOINT` is set
3. Lightweight in-process TracerProvider for local development and tests
"""

from __future__ import annotations

from contextlib import nullcontext
from typing import Any, Optional

from google_skills_coach.observability.logging_utils import get_logger

_TRACING_INITIALIZED = False
_LOGGER = get_logger("google_skills_coach.tracing")


class _FallbackSpan:
    """No-op span used only if opentelemetry-api is not installed."""

    def set_attribute(self, key: str, value: Any) -> None:
        return None

    def record_exception(self, exc: BaseException) -> None:
        return None


class _FallbackTracer:
    """No-op tracer used only if opentelemetry-api is not installed."""

    def start_as_current_span(self, name: str, **kwargs: Any) -> Any:
        return nullcontext(_FallbackSpan())


def init_tracing(
    service_name: str = "google-skills-coach-agent",
    *,
    enable_cloud_trace: bool = False,
    otlp_endpoint: Optional[str] = None,
) -> None:
    """Initialize OpenTelemetry TracerProvider once per process."""
    global _TRACING_INITIALIZED
    if _TRACING_INITIALIZED:
        return

    try:
        from opentelemetry import trace  # type: ignore[import-untyped]
        from opentelemetry.sdk.resources import Resource  # type: ignore[import-untyped]
        from opentelemetry.sdk.trace import TracerProvider  # type: ignore[import-untyped]
        from opentelemetry.sdk.trace.export import BatchSpanProcessor  # type: ignore[import-untyped]
    except ImportError:
        _LOGGER.warning(
            "OpenTelemetry SDK not installed; distributed tracing running in no-op mode.",
            extra={"event_type": "tracing_init_skipped"},
        )
        _TRACING_INITIALIZED = True
        return

    resource = Resource.create({"service.name": service_name})
    provider = TracerProvider(resource=resource)

    if enable_cloud_trace:
        try:
            from opentelemetry.exporter.cloud_trace import (  # type: ignore[import-untyped]
                CloudTraceSpanExporter,
            )

            provider.add_span_processor(BatchSpanProcessor(CloudTraceSpanExporter()))
            _LOGGER.info(
                "Configured Google Cloud Trace span exporter.",
                extra={"event_type": "tracing_exporter_configured", "event_data": {"exporter": "cloud_trace"}},
            )
        except Exception as exc:
            _LOGGER.warning(
                "Failed to initialize Cloud Trace exporter; continuing without it.",
                extra={"event_type": "tracing_exporter_error", "event_data": {"error": str(exc)}},
            )

    if otlp_endpoint:
        try:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import (  # type: ignore[import-untyped]
                OTLPSpanExporter,
            )

            provider.add_span_processor(
                BatchSpanProcessor(OTLPSpanExporter(endpoint=otlp_endpoint))
            )
            _LOGGER.info(
                "Configured OTLP span exporter.",
                extra={"event_type": "tracing_exporter_configured", "event_data": {"exporter": "otlp"}},
            )
        except Exception as exc:
            _LOGGER.warning(
                "Failed to initialize OTLP exporter; continuing without it.",
                extra={"event_type": "tracing_exporter_error", "event_data": {"error": str(exc)}},
            )

    trace.set_tracer_provider(provider)
    _TRACING_INITIALIZED = True


def get_tracer(name: str = "google_skills_coach") -> Any:
    """Return an OpenTelemetry tracer (or a safe fallback if OTel is unavailable)."""
    try:
        from opentelemetry import trace  # type: ignore[import-untyped]

        return trace.get_tracer(name)
    except ImportError:
        return _FallbackTracer()
