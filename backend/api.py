import json
import uuid
from contextlib import asynccontextmanager
from typing import AsyncGenerator

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from config import get_settings

settings = get_settings()

SUBAGENT_NAMES = {"research_agent", "code_agent", "writing_agent"}


# ── Lifespan ──────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Import agent here so it initialises after .env is loaded
    from agent import agent as _agent
    app.state.agent = _agent
    yield


# ── App ───────────────────────────────────────────────────────

app = FastAPI(title="General Purpose Assistant API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Request models ────────────────────────────────────────────

class ChatRequest(BaseModel):
    message: str
    thread_id: str | None = None
    checkpoint_id: str | None = None


class ResumeRequest(BaseModel):
    """Resume execution after a human-in-the-loop interrupt."""
    thread_id: str
    decision: dict  # {"type": "approve"} | {"type": "reject", "reason": ...}


class TimeTravelRequest(BaseModel):
    """Re-run from a specific past checkpoint."""
    thread_id: str
    checkpoint_id: str


# ── Content helpers ───────────────────────────────────────────

def _extract_text(content) -> str | None:
    """Extract plain text from a LangChain message content value."""
    if isinstance(content, str):
        return content or None
    if isinstance(content, list):
        parts = [
            item["text"]
            for item in content
            if isinstance(item, dict) and item.get("type") == "text"
        ]
        return "".join(parts) or None
    return None


def _extract_reasoning(content) -> str | None:
    """
    Extract reasoning / thinking tokens from content blocks.
    Handles both Anthropic thinking blocks and Google/Gemini thought blocks.
    """
    if not isinstance(content, list):
        return None
    parts = []
    for item in content:
        if not isinstance(item, dict):
            continue
        t = item.get("type", "")
        if t == "thinking":
            parts.append(item.get("thinking", ""))
        elif t == "reasoning":
            parts.append(item.get("reasoning", ""))
    return "".join(parts) or None


def _safe_json(obj) -> str:
    """JSON-encode a value, falling back to str() if not serialisable."""
    try:
        return json.dumps(obj)
    except Exception:
        return json.dumps(str(obj))


# ── Core SSE streaming logic ──────────────────────────────────

async def _stream_events(
    agent,
    input_data,
    config: dict,
    active_subagent_runs: dict[str, str] | None = None,
) -> AsyncGenerator[str, None]:
    """
    Iterate agent.astream_events and translate each LangGraph event into a
    typed SSE packet understood by the frontend.

    Supported outbound event types
    ───────────────────────────────
    thread_id        — resolved thread id
    token            — main-agent text chunk
    reasoning        — thinking / reasoning token (extended-thinking models)
    subagent_token   — token from a named subagent
    tool_start       — a tool invocation began  (includes args)
    tool_end         — a tool invocation ended  (includes result)
    interrupt        — HITL pause waiting for human decision
    structured_output — agent's structuredResponse value (if any)
    checkpoint       — latest checkpoint_id after the run
    error            — unrecoverable error
    done             — stream complete
    """
    if active_subagent_runs is None:
        active_subagent_runs = {}

    try:
        async for event in agent.astream_events(
            input_data,
            config=config,
            version="v2",
        ):
            event_name = event.get("event", "")

            # ── LLM token stream ──────────────────────────────────
            if event_name == "on_chat_model_stream":
                chunk = event["data"].get("chunk")
                if not (chunk and hasattr(chunk, "content")):
                    continue

                parent_ids: list[str] = event.get("parent_ids", [])
                active_subagent = next(
                    (
                        active_subagent_runs[pid]
                        for pid in parent_ids
                        if pid in active_subagent_runs
                    ),
                    None,
                )

                # Reasoning / thinking tokens (skip for subagent streams)
                if not active_subagent:
                    reasoning = _extract_reasoning(chunk.content)
                    if reasoning:
                        yield f"data: {json.dumps({'type': 'reasoning', 'content': reasoning})}\n\n"

                # Text tokens
                text = _extract_text(chunk.content)
                if text:
                    if active_subagent:
                        yield f"data: {json.dumps({'type': 'subagent_token', 'content': text, 'agent': active_subagent})}\n\n"
                    else:
                        yield f"data: {json.dumps({'type': 'token', 'content': text})}\n\n"

            # ── Tool start ────────────────────────────────────────
            elif event_name == "on_tool_start":
                tool_name = event.get("name", "tool")
                run_id = event.get("run_id", "")
                args = event["data"].get("input", {})
                args_dict = args if isinstance(args, dict) else {}

                if tool_name in SUBAGENT_NAMES:
                    active_subagent_runs[run_id] = tool_name

                yield (
                    f"data: {json.dumps({'type': 'tool_start', 'tool': tool_name, 'tool_call_id': run_id, 'args': args_dict})}\n\n"
                )

            # ── Tool end ──────────────────────────────────────────
            elif event_name == "on_tool_end":
                tool_name = event.get("name", "tool")
                run_id = event.get("run_id", "")
                active_subagent_runs.pop(run_id, None)

                output = event["data"].get("output")
                if output is None:
                    result_text = ""
                elif isinstance(output, str):
                    result_text = output[:2000]
                else:
                    result_text = _safe_json(output)[:2000]

                yield (
                    f"data: {json.dumps({'type': 'tool_end', 'tool': tool_name, 'tool_call_id': run_id, 'result': result_text})}\n\n"
                )

    except Exception as exc:
        # Human-in-the-loop interrupt surfaces as GraphInterrupt
        exc_type = type(exc).__name__
        if "Interrupt" in exc_type or "interrupt" in exc_type.lower():
            interrupts = getattr(exc, "interrupts", [])
            if interrupts:
                iv = interrupts[0]
                value = getattr(iv, "value", str(iv))
                if not isinstance(value, dict):
                    value = {"description": str(value)}
                yield f"data: {json.dumps({'type': 'interrupt', 'value': value})}\n\n"
            return  # don't emit done after interrupt

        yield f"data: {json.dumps({'type': 'error', 'message': str(exc)})}\n\n"

    # ── Post-stream: checkpoint + structured output ───────────
    try:
        state = await agent.aget_state(config)
        cp_id = state.config.get("configurable", {}).get("checkpoint_id")
        if cp_id:
            yield f"data: {json.dumps({'type': 'checkpoint', 'checkpoint_id': cp_id})}\n\n"

        structured = state.values.get("structuredResponse")
        if structured is not None:
            yield f"data: {json.dumps({'type': 'structured_output', 'data': structured})}\n\n"
    except Exception:
        pass

    yield f"data: {json.dumps({'type': 'done'})}\n\n"


def _sse_response(generator: AsyncGenerator[str, None]) -> StreamingResponse:
    return StreamingResponse(
        generator,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ── Endpoints ─────────────────────────────────────────────────

@app.post("/chat")
async def chat(request: ChatRequest):
    """
    Send a new user message and stream the agent's response.

    SSE events: thread_id, token, reasoning, subagent_token,
                tool_start, tool_end, interrupt, structured_output,
                checkpoint, error, done
    """
    agent = app.state.agent
    thread_id = request.thread_id or str(uuid.uuid4())
    config: dict = {"configurable": {"thread_id": thread_id}, "recursion_limit": 10000}
    if request.checkpoint_id:
        config["configurable"]["checkpoint_id"] = request.checkpoint_id

    async def _stream() -> AsyncGenerator[str, None]:
        yield f"data: {json.dumps({'type': 'thread_id', 'thread_id': thread_id})}\n\n"
        async for chunk in _stream_events(
            agent,
            {"messages": [{"role": "user", "content": request.message}]},
            config,
        ):
            yield chunk

    return _sse_response(_stream())


@app.post("/resume")
async def resume(request: ResumeRequest):
    """
    Resume graph execution after a human-in-the-loop interrupt.
    The `decision` object must have at minimum {"type": "approve"|"reject"|"edit"}.
    """
    try:
        from langgraph.types import Command
    except ImportError:
        from langgraph.pregel.types import Command  # type: ignore[no-redef]

    agent = app.state.agent
    config = {"configurable": {"thread_id": request.thread_id}, "recursion_limit": 10000}
    command = Command(resume=request.decision)

    async def _stream() -> AsyncGenerator[str, None]:
        yield f"data: {json.dumps({'type': 'thread_id', 'thread_id': request.thread_id})}\n\n"
        async for chunk in _stream_events(agent, command, config):
            yield chunk

    return _sse_response(_stream())


@app.post("/time-travel")
async def time_travel(request: TimeTravelRequest):
    """
    Fork execution from a past checkpoint and stream from there.
    Input is None so the graph replays state at that checkpoint.
    """
    agent = app.state.agent
    config = {
        "configurable": {
            "thread_id": request.thread_id,
            "checkpoint_id": request.checkpoint_id,
        },
        "recursion_limit": 10000,
    }

    async def _stream() -> AsyncGenerator[str, None]:
        yield f"data: {json.dumps({'type': 'thread_id', 'thread_id': request.thread_id})}\n\n"
        async for chunk in _stream_events(agent, None, config):
            yield chunk

    return _sse_response(_stream())


@app.get("/threads/{thread_id}/history")
async def get_thread_history(thread_id: str):
    """
    Return the checkpoint history for a thread (time travel).
    Each entry has: checkpointId, createdAt, messageCount, next.
    """
    agent = app.state.agent
    config = {"configurable": {"thread_id": thread_id}}
    history = []
    try:
        for state in agent.get_state_history(config):
            cp_id = state.config.get("configurable", {}).get("checkpoint_id", "")
            messages = state.values.get("messages", [])
            history.append(
                {
                    "checkpointId": cp_id,
                    "createdAt": str(getattr(state, "created_at", "")),
                    "messageCount": len(messages),
                    "next": list(state.next) if state.next else [],
                }
            )
    except Exception:
        pass
    return {"history": history}


@app.get("/health")
async def health():
    return {"status": "ok"}


# ── Entry point ───────────────────────────────────────────────

if __name__ == "__main__":
    uvicorn.run(
        "api:app",
        host=settings.host,
        port=settings.port,
        reload=settings.reload,
    )
