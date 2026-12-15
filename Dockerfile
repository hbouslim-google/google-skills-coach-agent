FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080

WORKDIR /app

# Create non-root user for container security best practices
RUN useradd --create-home --shell /bin/bash appuser

COPY pyproject.toml README.md ./
COPY data/ ./data/
COPY google_skills_coach/ ./google_skills_coach/

RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir ".[gcp]" \
    && mkdir -p /app/local_state/exports \
    && chown -R appuser:appuser /app

USER appuser

EXPOSE 8080

CMD ["uvicorn", "google_skills_coach.server:api", "--host", "0.0.0.0", "--port", "8080"]
