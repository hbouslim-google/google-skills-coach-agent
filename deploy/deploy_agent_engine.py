"""Portable deployment script for Vertex AI Agent Engine.

Usage:
    export GOOGLE_CLOUD_PROJECT="your-project-id"
    export GOOGLE_CLOUD_LOCATION="us-central1"
    export STAGING_BUCKET="gs://your-staging-bucket"
    python deploy/deploy_agent_engine.py
"""

from __future__ import annotations

import os
import sys

import vertexai
from vertexai import agent_engines

from google_skills_coach.agent import app
from google_skills_coach.observability.logging_utils import get_logger

_LOGGER = get_logger("google_skills_coach.deploy")


def main() -> int:
    project_id = os.getenv("GOOGLE_CLOUD_PROJECT")
    location = os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1")
    staging_bucket = os.getenv("STAGING_BUCKET")

    if not project_id or not staging_bucket:
        _LOGGER.error(
            "Missing required Vertex AI deployment environment variables.",
            extra={
                "event_type": "deploy_config_error",
                "event_data": {
                    "has_project": bool(project_id),
                    "has_staging_bucket": bool(staging_bucket),
                },
            },
        )
        return 1

    vertexai.init(project=project_id, location=location, staging_bucket=staging_bucket)
    remote_app = agent_engines.create(
        agent_engine=app,
        display_name="google-skills-coach-agent",
        description="Portable Google Skills Learning Roadmap & Certification Coach Agent",
        requirements=[
            "google-adk>=1.15.0",
            "pydantic>=2.7.0",
            "sqlalchemy[asyncio]>=2.0.0",
            "greenlet>=3.0.0",
            "aiosqlite>=0.20.0",
            "opentelemetry-api>=1.25.0",
            "opentelemetry-sdk>=1.25.0",
            "opentelemetry-exporter-gcp-trace>=1.7.0",
            "google-cloud-secret-manager>=2.20.0",
            "google-cloud-dlp>=3.18.0",
        ],
    )
    _LOGGER.info(
        "Successfully deployed agent to Vertex AI Agent Engine.",
        extra={
            "event_type": "deploy_success",
            "event_data": {"resource_name": remote_app.resource_name},
        },
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
