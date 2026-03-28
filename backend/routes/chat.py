"""Chat, resume, time-travel, and thread history endpoints."""

import asyncio
import datetime
import json
import uuid
from typing import AsyncGenerator

from fastapi import APIRouter

from routes.deps import AgentDep
from schemas import AttachmentItem, ChatRequest, ResumeRequest, ThreadHistoryResponse, TimeTravelRequest
from services.streaming import sse_response, stream_agent_events

router = APIRouter()

_MYT = datetime.timezone(datetime.timedelta(hours=8))

_SKILLS_REMINDER = """
---
[REMINDER — SKILLS] Before responding to this message, check /skills/ for a relevant skill. 
Read the matching SKILL.md before tackling any domain-specific task."""

_WORKSPACE_REMINDER = """
[REMINDER — WORKSPACE UPKEEP] After delivering your response, complete each applicable step:
1. USER INSIGHT   → Learned a new preference or fact about the user? Update core/USER.md.
2. DAILY LOG      → Append a brief entry to memory/daily/{today}.md (create file if missing).
3. TASK TRACKING  → Task started, progressed, or completed? Update tasks/active.md and tasks/completed.md.
4. STATE SYNC     → Write latest context and timestamp to state/current_state.json.
5. SKILL CAPTURE  → Reusable pattern emerged not covered by an existing skill? Create or update /skills/<topic>/SKILL.md.
Steps 1-4 are always checked. Step 5 only when a genuinely new pattern emerges.
You need to manage your workspace consistently to maintain and improve your performance over time.
"""


def _now_myt() -> str:
    return datetime.datetime.now(_MYT).strftime("%Y-%m-%d %H:%M:%S MYT")


def _with_reminders(content: list | str) -> list | str:
    """Append skills and workspace reminders to the user message content."""
    reminder_text = _SKILLS_REMINDER + "\n" + _WORKSPACE_REMINDER
    if isinstance(content, list):
        return content + [{"type": "text", "text": reminder_text}]
    return content + reminder_text


def _build_user_content(message: str, attachments: list[AttachmentItem] | None) -> list | str:
    """Build a LangChain-compatible message content from text + attachments.

    Returns a plain string when there are no attachments, or a list of content
    blocks (text / image_url) for multimodal messages.
    """
    if not attachments:
        return message

    content: list = []
    if message:
        content.append({"type": "text", "text": message})

    for att in attachments:
        if att.mime_type.startswith("image/"):
            content.append({
                "type": "image_url",
                "image_url": {"url": f"data:{att.mime_type};base64,{att.content}"},
            })
        elif att.is_text:
            ext = att.name.rsplit(".", 1)[-1].lower() if "." in att.name else ""
            fence = f"```{ext}" if ext else "```"
            content.append({
                "type": "text",
                "text": f"\n\n📎 **{att.name}**:\n{fence}\n{att.content}\n```",
            })
        else:
            content.append({
                "type": "text",
                "text": f"\n\n📎 **{att.name}** (binary file)",
            })

    return content if content else (message or " ")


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

    user_content = _with_reminders(_build_user_content(body.message, body.attachments))

    async def _stream() -> AsyncGenerator[str, None]:
        yield f"data: {json.dumps({'type': 'thread_id', 'thread_id': thread_id})}\n\n"
        async for chunk in stream_agent_events(
            agent,
            {
                "messages": [
                    {"role": "system", "content": f"Current datetime: {_now_myt()}"},
                    {"role": "user", "content": user_content},
                ]
            },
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
    """Fork execution from a past checkpoint and stream from there."""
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
            rows.append({
                "checkpointId": cp_id,
                "createdAt": str(getattr(state, "created_at", "")),
                "messageCount": len(messages),
                "next": list(state.next) if state.next else [],
            })
        return rows

    try:
        history = await asyncio.to_thread(_collect_history)
    except Exception:
        history = []

    return ThreadHistoryResponse(history=history)
