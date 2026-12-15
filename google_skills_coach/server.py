"""Portable FastAPI server entrypoint for Docker, Cloud Run, or Kubernetes deployments."""

from __future__ import annotations

import os
from typing import Any, Optional

from fastapi import FastAPI
from google.genai import types as genai_types
from pydantic import BaseModel, Field

from google_skills_coach.agent import create_runner, session_service
from google_skills_coach.config import get_config
from google_skills_coach.memory import get_memory_consolidator
from google_skills_coach.observability.logging_utils import get_logger
from google_skills_coach.observability.tracing import get_tracer

_LOGGER = get_logger("google_skills_coach.server")
_TRACER = get_tracer("google_skills_coach.server")

api = FastAPI(
    title="Google Skills Learning Roadmap & Certification Coach API",
    version="0.1.0",
)

_runner = create_runner()


class ChatRequest(BaseModel):
    """HTTP chat payload for invoking the Google Skills Coach agent."""

    user_id: str = Field(..., min_length=1, max_length=100)
    session_id: Optional[str] = Field(default=None, max_length=120)
    message: str = Field(..., min_length=1, max_length=4000)


class ChatResponse(BaseModel):
    """Structured HTTP chat response."""

    session_id: str
    reply: str
    pending_confirmations: list[dict[str, Any]] = Field(default_factory=list)


@api.get("/healthz")
async def healthz() -> dict[str, str]:
    """Liveness/readiness endpoint for Cloud Run and Kubernetes probes."""
    cfg = get_config()
    return {"status": "ok", "app": cfg.app_name}


@api.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest) -> ChatResponse:
    """Execute one conversational turn with persistent session state and tracing."""
    cfg = get_config()
    with _TRACER.start_as_current_span("http.post.chat") as span:
        span.set_attribute("user.id_present", bool(request.user_id))

        session_id = request.session_id
        if not session_id:
            session = await session_service.create_session(
                app_name=cfg.app_name,
                user_id=request.user_id,
            )
            session_id = session.id

        user_content = genai_types.Content(
            role="user",
            parts=[genai_types.Part(text=request.message)],
        )

        reply_parts: list[str] = []
        pending_confirmations: list[dict[str, Any]] = []

        async for event in _runner.run_async(
            user_id=request.user_id,
            session_id=session_id,
            new_message=user_content,
        ):
            if event.content and event.content.parts:
                for part in event.content.parts:
                    if getattr(part, "text", None):
                        reply_parts.append(part.text)
            actions = getattr(event, "actions", None)
            if actions and getattr(actions, "requested_tool_confirmations", None):
                for call_id, conf in actions.requested_tool_confirmations.items():
                    pending_confirmations.append({"call_id": call_id, "hint": str(conf)})

        _LOGGER.info(
            "Completed chat turn.",
            extra={
                "event_type": "http_chat_completed",
                "event_data": {
                    "session_id": session_id,
                    "pending_confirmations_count": len(pending_confirmations),
                },
            },
        )
        return ChatResponse(
            session_id=session_id,
            reply="\n".join(reply_parts).strip(),
            pending_confirmations=pending_confirmations,
        )


@api.on_event("shutdown")
async def shutdown_event() -> None:
    """Flush any pending async background memory consolidation tasks on graceful shutdown."""
    await get_memory_consolidator().flush()


if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("PORT", "8080"))
    uvicorn.run("google_skills_coach.server:api", host="0.0.0.0", port=port)
