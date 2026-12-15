"""Portable configuration and secure secret management for Google Skills Coach Agent.

Supports zero-GCP local runs via `.env` as well as production Google Cloud deployments
using Google Cloud Secret Manager (`SECRET_BACKEND=gcp_secret_manager`).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover - optional in minimal environments
    pass

_PROJECT_ROOT = Path(__file__).resolve().parent.parent


class SecretManagerError(RuntimeError):
    """Raised when a required secret cannot be retrieved securely."""


def fetch_secret(
    env_var_name: str,
    secret_name: Optional[str] = None,
    *,
    backend: Optional[str] = None,
    project_id: Optional[str] = None,
) -> Optional[str]:
    """Retrieve a secret from either environment variables or GCP Secret Manager.

    Never hardcode credentials or API keys in source code. In production, set
    `SECRET_BACKEND=gcp_secret_manager` and grant the runtime service account
    `roles/secretmanager.secretAccessor`.
    """
    resolved_backend = (backend or os.getenv("SECRET_BACKEND", "env")).strip().lower()

    if resolved_backend == "gcp_secret_manager":
        gcp_project = project_id or os.getenv("GOOGLE_CLOUD_PROJECT")
        target_secret = secret_name or os.getenv(f"{env_var_name}_SECRET_NAME", env_var_name)
        if not gcp_project:
            raise SecretManagerError(
                "GOOGLE_CLOUD_PROJECT must be set when SECRET_BACKEND=gcp_secret_manager."
            )
        try:
            from google.cloud import secretmanager  # type: ignore[import-untyped]
        except ImportError as exc:
            raise SecretManagerError(
                "google-cloud-secret-manager is required for gcp_secret_manager backend. "
                "Install with `pip install '.[gcp]'`."
            ) from exc

        client = secretmanager.SecretManagerServiceClient()
        resource_name = f"projects/{gcp_project}/secrets/{target_secret}/versions/latest"
        response = client.access_secret_version(request={"name": resource_name})
        return response.payload.data.decode("utf-8").strip()

    if resolved_backend == "env":
        return os.getenv(env_var_name)

    raise SecretManagerError(
        f"Unsupported SECRET_BACKEND='{resolved_backend}'. Use 'env' or 'gcp_secret_manager'."
    )


@dataclass(frozen=True)
class AgentConfig:
    """Centralized, environment-driven settings for portability across platforms."""

    app_name: str = "google_skills_coach"
    model_fast: str = field(default_factory=lambda: os.getenv("MODEL_FAST", "gemini-2.5-flash"))
    model_pro: str = field(default_factory=lambda: os.getenv("MODEL_PRO", "gemini-2.5-pro"))

    use_vertex_ai: bool = field(
        default_factory=lambda: os.getenv("GOOGLE_GENAI_USE_VERTEXAI", "FALSE").upper() == "TRUE"
    )
    gcp_project: Optional[str] = field(default_factory=lambda: os.getenv("GOOGLE_CLOUD_PROJECT"))
    gcp_location: str = field(default_factory=lambda: os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1"))

    secret_backend: str = field(default_factory=lambda: os.getenv("SECRET_BACKEND", "env"))
    api_key_secret_name: str = field(
        default_factory=lambda: os.getenv(
            "GOOGLE_API_KEY_SECRET_NAME", "google-skills-coach-api-key"
        )
    )

    session_db_url: str = field(
        default_factory=lambda: os.getenv(
            "SESSION_DB_URL",
            f"sqlite+aiosqlite:///{(_PROJECT_ROOT / 'local_state' / 'sessions.db').as_posix()}",
        )
    )
    memory_db_path: Path = field(
        default_factory=lambda: Path(
            os.getenv("MEMORY_DB_PATH", str(_PROJECT_ROOT / "local_state" / "learner_memory.db"))
        )
    )
    catalog_path: Path = field(
        default_factory=lambda: Path(
            os.getenv("CATALOG_PATH", str(_PROJECT_ROOT / "data" / "google_skills_catalog.json"))
        )
    )
    certifications_path: Path = field(
        default_factory=lambda: Path(
            os.getenv("CERTIFICATIONS_PATH", str(_PROJECT_ROOT / "data" / "certifications.json"))
        )
    )
    roadmap_export_dir: Path = field(
        default_factory=lambda: Path(
            os.getenv("ROADMAP_EXPORT_DIR", str(_PROJECT_ROOT / "local_state" / "exports"))
        )
    )

    compaction_interval: int = field(
        default_factory=lambda: int(os.getenv("COMPACTION_INTERVAL", "4"))
    )
    compaction_overlap_size: int = field(
        default_factory=lambda: int(os.getenv("COMPACTION_OVERLAP_SIZE", "1"))
    )
    compaction_token_threshold: int = field(
        default_factory=lambda: int(os.getenv("COMPACTION_TOKEN_THRESHOLD", "6000"))
    )

    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"))
    pii_redaction_backend: str = field(
        default_factory=lambda: os.getenv("PII_REDACTION_BACKEND", "regex")
    )
    otel_service_name: str = field(
        default_factory=lambda: os.getenv("OTEL_SERVICE_NAME", "google-skills-coach-agent")
    )
    enable_cloud_trace: bool = field(
        default_factory=lambda: os.getenv("ENABLE_CLOUD_TRACE", "FALSE").upper() == "TRUE"
    )
    otlp_endpoint: Optional[str] = field(
        default_factory=lambda: os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
    )

    def ensure_local_directories(self) -> None:
        """Create local state and export directories if using local filesystem paths."""
        self.memory_db_path.parent.mkdir(parents=True, exist_ok=True)
        self.roadmap_export_dir.mkdir(parents=True, exist_ok=True)
        if self.session_db_url.startswith("sqlite"):
            (_PROJECT_ROOT / "local_state").mkdir(parents=True, exist_ok=True)

    def bootstrap_api_key_if_needed(self) -> None:
        """Populate GOOGLE_API_KEY from Secret Manager when not using Vertex AI."""
        if self.use_vertex_ai:
            return
        if os.getenv("GOOGLE_API_KEY"):
            return
        secret_value = fetch_secret(
            "GOOGLE_API_KEY",
            secret_name=self.api_key_secret_name,
            backend=self.secret_backend,
            project_id=self.gcp_project,
        )
        if secret_value:
            os.environ["GOOGLE_API_KEY"] = secret_value


_CONFIG: Optional[AgentConfig] = None


def get_config() -> AgentConfig:
    """Return a cached AgentConfig instance."""
    global _CONFIG
    if _CONFIG is None:
        _CONFIG = AgentConfig()
        _CONFIG.ensure_local_directories()
    return _CONFIG
