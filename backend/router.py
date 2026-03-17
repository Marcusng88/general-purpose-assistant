"""API route handlers for the General Purpose Assistant."""

import asyncio
import json
import mimetypes
import uuid
from pathlib import Path
from typing import Annotated, Any, AsyncGenerator

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response

from schemas import (
    ChatRequest,
    HealthResponse,
    ResumeRequest,
    ThreadHistoryResponse,
    TimeTravelRequest,
)
from streaming import sse_response, stream_agent_events

WORKSPACE = Path(__file__).parent / "workspace"
_EXCLUDED_NAMES = {"AGENTS.md", "SOUL.md", "SKILL.md"}
_EXCLUDED_DIRS = {"skills"}

router = APIRouter()


# ── Dependency ─────────────────────────────────────────────────────────────────

def get_agent(request: Request) -> Any:
    """Resolve the agent from application state."""
    return request.app.state.agent


AgentDep = Annotated[Any, Depends(get_agent)]


# ── Endpoints ──────────────────────────────────────────────────────────────────

@router.post("/chat")
async def chat(body: ChatRequest, agent: AgentDep) -> None:
    """
    Send a new user message and stream the agent's response.

    SSE events: thread_id, token, reasoning, subagent_token,
                tool_start, tool_end, interrupt, structured_output,
                checkpoint, error, done
    """
    thread_id = body.thread_id or str(uuid.uuid4())
    config: dict = {"configurable": {"thread_id": thread_id}, "recursion_limit": 10000}
    if body.checkpoint_id:
        config["configurable"]["checkpoint_id"] = body.checkpoint_id

    async def _stream() -> AsyncGenerator[str, None]:
        yield f"data: {json.dumps({'type': 'thread_id', 'thread_id': thread_id})}\n\n"
        async for chunk in stream_agent_events(
            agent,
            {"messages": [{"role": "user", "content": body.message}]},
            config,
        ):
            yield chunk

    return sse_response(_stream())


@router.post("/resume")
async def resume(body: ResumeRequest, agent: AgentDep) -> None:
    """
    Resume graph execution after a human-in-the-loop interrupt.
    The `decision` dict must have at minimum {"type": "approve"|"reject"|"edit"}.
    """
    try:
        from langgraph.types import Command
    except ImportError:
        from langgraph.pregel.types import Command  # type: ignore[no-redef]

    config = {"configurable": {"thread_id": body.thread_id}, "recursion_limit": 10000}
    command = Command(resume=body.decision)

    async def _stream() -> AsyncGenerator[str, None]:
        yield f"data: {json.dumps({'type': 'thread_id', 'thread_id': body.thread_id})}\n\n"
        async for chunk in stream_agent_events(agent, command, config):
            yield chunk

    return sse_response(_stream())


@router.post("/time-travel")
async def time_travel(body: TimeTravelRequest, agent: AgentDep) -> None:
    """
    Fork execution from a past checkpoint and stream from there.
    Input is None so the graph replays state at that checkpoint.
    """
    config = {
        "configurable": {
            "thread_id": body.thread_id,
            "checkpoint_id": body.checkpoint_id,
        },
        "recursion_limit": 10000,
    }

    async def _stream() -> AsyncGenerator[str, None]:
        yield f"data: {json.dumps({'type': 'thread_id', 'thread_id': body.thread_id})}\n\n"
        async for chunk in stream_agent_events(agent, None, config):
            yield chunk

    return sse_response(_stream())


@router.get("/threads/{thread_id}/history", response_model=ThreadHistoryResponse)
async def get_thread_history(thread_id: str, agent: AgentDep) -> ThreadHistoryResponse:
    """
    Return the checkpoint history for a thread (used for time travel).
    Each entry has: checkpointId, createdAt, messageCount, next.

    get_state_history is synchronous — offloaded to a thread to avoid blocking the event loop.
    """
    config = {"configurable": {"thread_id": thread_id}}

    def _collect_history() -> list[dict]:
        rows = []
        for state in agent.get_state_history(config):
            cp_id = state.config.get("configurable", {}).get("checkpoint_id", "")
            messages = state.values.get("messages", [])
            rows.append(
                {
                    "checkpointId": cp_id,
                    "createdAt": str(getattr(state, "created_at", "")),
                    "messageCount": len(messages),
                    "next": list(state.next) if state.next else [],
                }
            )
        return rows

    try:
        history = await asyncio.to_thread(_collect_history)
    except Exception:
        history = []

    return ThreadHistoryResponse(history=history)


@router.get("/workspace")
async def list_workspace_files() -> dict:
    """List all artifact files in the workspace, excluding skills/, AGENTS.md, and SOUL.md."""
    files = []
    if WORKSPACE.exists():
        for path in sorted(WORKSPACE.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(WORKSPACE)
            parts = rel.parts
            # Skip files inside excluded dirs or with excluded names
            if any(p in _EXCLUDED_DIRS for p in parts[:-1]):
                continue
            if parts[-1] in _EXCLUDED_NAMES:
                continue
            files.append({"path": rel.as_posix(), "name": path.name})
    return {"files": files}


@router.get("/workspace/content")
async def get_workspace_file(path: str = Query(...)) -> Response:
    """Return the content of a workspace file by relative path."""
    # Sanitize: resolve and ensure it stays inside WORKSPACE
    try:
        target = (WORKSPACE / path).resolve()
        target.relative_to(WORKSPACE.resolve())  # raises ValueError if outside
    except (ValueError, Exception):
        raise HTTPException(status_code=400, detail="Invalid path")

    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")

    content = target.read_bytes()
    mime, _ = mimetypes.guess_type(str(target))
    return Response(content=content, media_type=mime or "application/octet-stream")


@router.put("/workspace/content")
async def update_workspace_file(request: Request, path: str = Query(...)) -> dict:
    """Update (overwrite) the content of a workspace file by relative path."""
    try:
        target = (WORKSPACE / path).resolve()
        target.relative_to(WORKSPACE.resolve())
    except (ValueError, Exception):
        raise HTTPException(status_code=400, detail="Invalid path")

    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")

    body = await request.body()
    target.write_bytes(body)
    return {"saved": path}


@router.delete("/workspace/content")
async def delete_workspace_file(path: str = Query(...)) -> dict:
    """Delete a workspace file by relative path."""
    try:
        target = (WORKSPACE / path).resolve()
        target.relative_to(WORKSPACE.resolve())
    except (ValueError, Exception):
        raise HTTPException(status_code=400, detail="Invalid path")

    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")

    target.unlink()
    return {"deleted": path}


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    return HealthResponse(status="ok")
