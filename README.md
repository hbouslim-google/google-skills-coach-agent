# Google Skills Learning Roadmap & Certification Coach Agent

An open-source, portable multi-agent education assistant (**Agents for Good — Education**) built with **Google Agent Development Kit (ADK)** that simplifies building personalized **Google Skills** (`https://www.skills.google`) study plans and coaching learners toward public **Google Cloud Certifications**.

## Problem & Solution

Learners and cloud teams often struggle to turn dozens of courses, hands-on labs, and skill badges into a realistic week-by-week plan — especially when combining multiple topics (e.g., *AI & ML + Cloud Security*) or preparing for role-based certifications (*PCA, PDE, PMLE, PCSE, ACE*, etc.).

This agent solves that in two modes:
1. **Single- or Multi-Topic Study Roadmaps:** Browse the full Google Skills topic taxonomy, pick one or combine multiple topics, set your weekly study budget, and receive a prerequisite-ordered week-by-week schedule (Courses → Hands-on Labs → Skill Badges) with Markdown & `.ics` calendar export.
2. **Adaptive Certification Coach:** Practice with original, scenario-based exam questions mapped to official public exam blueprints, track mastery across domains, and get targeted Google Skills lab recommendations for weak areas.

---

## Architecture

```mermaid
flowchart TD
    User["Learner (ADK Web / CLI / REST API)"] --> Plugins["ADK Plugins: GuardrailsPlugin + ObservabilityPlugin"]
    Plugins --> Coordinator["google_skills_coach_coordinator (Gemini 2.5 Flash)"]

    Coordinator -->|Browse Topics & Certs| T1["list_available_google_skills_topics"]
    Coordinator -->|Build Study Roadmap| Seq["roadmap_pipeline_agent (SequentialAgent)"]
    Coordinator -->|Certification Coaching| Coach["certification_coach_agent (Gemini 2.5 Pro)"]

    subgraph Seq["roadmap_pipeline_agent (SequentialAgent)"]
        Par["research_parallel_agent (ParallelAgent)"]
        Arch["roadmap_architect_agent (Gemini 2.5 Pro)"]
        Par --> Arch
    end

    Par --> Curator["catalog_curator_agent (Gemini 2.5 Flash)"]
    Par --> Blueprint["exam_blueprint_agent (Gemini 2.5 Flash)"]

    Arch --> Sched["calculate_weekly_study_schedule"]
    Arch -->|HITL Confirmation Gate| Commit["commit_study_roadmap_plan (.md + .ics)"]

    Coach --> Quiz["record_learner_quiz_assessment"]
    Quiz -->|Non-blocking asyncio task| AsyncMem["AsyncMemoryConsolidator (PII-scrubbed SQLite / DB)"]

    Plugins -->|Structured JSON + PII Redaction| Logs["Cloud Logging / stdout"]
    Plugins -->|OpenTelemetry Spans| Trace["Cloud Trace / OTLP (Jaeger)"]
```

---

## Deploy Anywhere (Portable Quickstart)

### 1. Local Quickstart (Zero GCP Project Required)

```bash
git clone <your-public-repo-url>
cd google-skills-coach-agent

python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

cp .env.example .env
# Add your GOOGLE_API_KEY in .env (from Google AI Studio)

# Launch the interactive ADK Dev UI (supports HITL confirmations & trace viewer)
adk web .

# Or run via ADK CLI
adk run google_skills_coach
```

### 2. Portable Docker & Local OpenTelemetry Tracing (Jaeger)

```bash
cp .env.example .env
docker compose up --build
```
- **Agent API:** `http://localhost:8080/healthz` and `POST http://localhost:8080/chat`
- **Jaeger Trace UI:** `http://localhost:16686`

### 3. Deploy to Google Cloud Run with Terraform (IaC)

```bash
# Build & push container image
gcloud builds submit --tag us-central1-docker.pkg.dev/<PROJECT_ID>/agent-containers/google-skills-coach-agent:latest

# Provision Cloud Run, Artifact Registry, Secret Manager, and least-privilege IAM
cd terraform
cp terraform.tfvars.example terraform.tfvars
# Edit terraform.tfvars with your project_id and container_image
terraform init
terraform plan
terraform apply
```

### 4. Deploy to Vertex AI Agent Engine

```bash
pip install -e ".[gcp]"
export GOOGLE_CLOUD_PROJECT="your-project-id"
export GOOGLE_CLOUD_LOCATION="us-central1"
export STAGING_BUCKET="gs://your-staging-bucket"

# Using the included portable deploy script:
python deploy/deploy_agent_engine.py

# Or via ADK CLI:
adk deploy agent_engine --project="$GOOGLE_CLOUD_PROJECT" --region="$GOOGLE_CLOUD_LOCATION" google_skills_coach
```

---

## Customizing the Catalog (Zero Code Changes)

All topics, courses, labs, skill badges, and certification blueprints live in externalized JSON files:
- [`data/google_skills_catalog.json`](data/google_skills_catalog.json) — 10 public Google Skills topics (`cloud_foundations`, `ai_and_ml`, `security`, `infrastructure`, `data_engineering`, `networking`, `devops_and_sre`, `application_development`, `databases`, `workspace_and_productivity`)
- [`data/certifications.json`](data/certifications.json) — 10 public Google Cloud certifications (`CDL`, `GENAI_LEADER`, `ACE`, `PCA`, `PDE`, `PMLE`, `PCSE`, `PCDE`, `PCNE`, `PCDBE`)

Override `CATALOG_PATH` or `CERTIFICATIONS_PATH` in `.env` to plug in your own curated catalog without modifying Python code.

---

## Testing & Evaluation

```bash
# Run unit tests + golden-dataset regression harness
pytest -v

# Run ADK CLI evaluation against the golden dataset (requires model credentials)
adk eval google_skills_coach tests/evals/golden_dataset.evalset.json
```

---

## AgentOps Engineering Reference

| Pillar | Implementation | Key Files |
| :--- | :--- | :--- |
| **Tool & Interface Design** | Verb-noun tools, detailed docstrings, strict Pydantic v2 JSON schemas, guided recovery errors | `google_skills_coach/schemas.py`, `google_skills_coach/tools/` |
| **Context & Memory** | Pedagogical constitution, `EventsCompactionConfig`, `DatabaseSessionService`, TF-IDF catalog index, `AsyncMemoryConsolidator` | `google_skills_coach/prompts.py`, `google_skills_coach/agent.py`, `google_skills_coach/memory.py` |
| **Orchestration & Logic** | `Coordinator` + `ParallelAgent` + `SequentialAgent`, Flash/Pro model routing, `GuardrailsPlugin`, `FunctionTool(require_confirmation=True)` HITL | `google_skills_coach/agent.py`, `google_skills_coach/plugins/guardrails_plugin.py` |
| **Observability & Tracing** | Structured JSON logging, `before_tool` (intent) & `after_tool` (outcome) logs, OpenTelemetry (Cloud Trace/OTLP), Cloud DLP + regex PII redaction | `google_skills_coach/observability/`, `google_skills_coach/plugins/observability_plugin.py` |
| **Infrastructure & CI/CD** | Golden eval dataset + `pytest` harness, GitHub Actions CI, Terraform IaC, Dockerfile, Vertex AI deploy script, Secret Manager loader | `tests/evals/`, `.github/workflows/ci.yml`, `terraform/`, `Dockerfile`, `google_skills_coach/config.py` |
