"""API route handlers for the General Purpose Assistant."""

import asyncio
import datetime
import json
import mimetypes
import uuid
from pathlib import Path, PurePosixPath
from typing import Annotated, Any, AsyncGenerator

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response

from schemas import (
    AttachmentItem,
    ChatRequest,
    HealthResponse,
    ResumeRequest,
    ThreadHistoryResponse,
    TimeTravelRequest,
)
from streaming import sse_response, stream_agent_events

WORKSPACE = Path(__file__).parent / "workspace"

# All agent-internal top-level directories — never shown to users
_EXCLUDED_DIRS = {
    "core", "memory", "tasks", "planning", "reflection",
    "knowledge", "cron", "state", "skills",
}


def _is_excluded(parts: tuple[str, ...]) -> bool:
    """True if this path should be hidden from the workspace file listing."""
    # Hide anything inside an agent-internal directory
    if parts[0] in _EXCLUDED_DIRS:
        return True
    # Hide all markdown files (agent config / memory)
    if parts[-1].endswith(".md"):
        return True
    return False

_MYT = datetime.timezone(datetime.timedelta(hours=8))


def _now_myt() -> str:
    return datetime.datetime.now(_MYT).strftime("%Y-%m-%d %H:%M:%S MYT")


router = APIRouter()


# ── Helpers ─────────────────────────────────────────────────────────────────────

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

    user_content = _build_user_content(body.message, body.attachments)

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
async def list_workspace_files(request: Request) -> dict:
    """List all files in the sandbox's PC directory (or local workspace in non-sandbox mode).

    In sandbox mode, lists /home/daytona/PC (the user's personal workspace).
    Paths are returned as absolute sandbox paths so content endpoints can resolve them directly.
    """
    using_sandbox: bool = getattr(request.app.state, "using_sandbox", False)
    sandbox_home: str | None = getattr(request.app.state, "sandbox_home", None)
    backend = getattr(request.app.state, "backend", None)

    if using_sandbox and backend is not None and sandbox_home:
        # PC directory lives alongside workspace: /home/daytona/PC
        pc_dir = str(PurePosixPath(sandbox_home).parent / "PC")
        try:
            file_infos = await asyncio.to_thread(
                backend.glob_info, "**/*", pc_dir
            )
        except Exception:
            return {"files": []}

        files = []
        for fi in file_infos:
            if fi.get("is_dir"):
                continue
            abs_path: str = fi["path"]
            name = PurePosixPath(abs_path).name
            if not name:
                continue
            # Return the full absolute path so the content endpoint can use it directly
            files.append({"path": abs_path, "name": name})
        return {"files": sorted(files, key=lambda f: f["path"])}

    # --- Local filesystem ---
    files = []
    if WORKSPACE.exists():
        for path in sorted(WORKSPACE.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(WORKSPACE)
            parts = rel.parts
            if _is_excluded(parts):
                continue
            files.append({"path": rel.as_posix(), "name": path.name})
    return {"files": files}


@router.get("/workspace/config")
async def list_config_files(request: Request) -> dict:
    """List all markdown (.md) files in the agent's workspace (config / memory files).

    In sandbox mode, scans the entire sandbox_home for *.md files.
    Paths are returned relative to sandbox_home so content endpoints can resolve them.
    """
    using_sandbox: bool = getattr(request.app.state, "using_sandbox", False)
    sandbox_home: str | None = getattr(request.app.state, "sandbox_home", None)
    backend = getattr(request.app.state, "backend", None)

    if using_sandbox and backend is not None and sandbox_home:
        try:
            file_infos = await asyncio.to_thread(
                backend.glob_info, "**/*.md", sandbox_home
            )
        except Exception:
            return {"files": []}
        files = []
        for fi in file_infos:
            if fi.get("is_dir"):
                continue
            full_path: str = fi["path"]
            rel = full_path.removeprefix(sandbox_home).lstrip("/")
            if not rel:
                continue
            parts = PurePosixPath(rel).parts
            files.append({"path": rel, "name": parts[-1]})
        return {"files": sorted(files, key=lambda f: f["path"])}

    # --- Local filesystem ---
    files = []
    if WORKSPACE.exists():
        for path in sorted(WORKSPACE.rglob("*.md")):
            if not path.is_file():
                continue
            rel = path.relative_to(WORKSPACE)
            files.append({"path": rel.as_posix(), "name": path.name})
    return {"files": files}


@router.get("/workspace/content")
async def get_workspace_file(request: Request, path: str = Query(...)) -> Response:
    """Return the raw bytes of a workspace file by relative path."""
    using_sandbox: bool = getattr(request.app.state, "using_sandbox", False)
    sandbox_home: str | None = getattr(request.app.state, "sandbox_home", None)
    backend = getattr(request.app.state, "backend", None)

    if using_sandbox and backend is not None and sandbox_home:
        # Absolute paths (e.g. /home/daytona/PC/...) are used as-is; relative paths are under sandbox_home
        full_path = path if path.startswith("/") else f"{sandbox_home}/{path}"
        try:
            results = await asyncio.to_thread(backend.download_files, [full_path])
        except Exception:
            raise HTTPException(status_code=500, detail="Sandbox download failed")
        if not results or results[0].content is None:
            raise HTTPException(status_code=404, detail="File not found in sandbox")
        content = results[0].content
        mime, _ = mimetypes.guess_type(path)
        return Response(content=content, media_type=mime or "application/octet-stream")

    # --- Local filesystem ---
    try:
        target = (WORKSPACE / path).resolve()
        target.relative_to(WORKSPACE.resolve())
    except (ValueError, Exception):
        raise HTTPException(status_code=400, detail="Invalid path")
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    content = target.read_bytes()
    mime, _ = mimetypes.guess_type(str(target))
    return Response(content=content, media_type=mime or "application/octet-stream")


@router.put("/workspace/content")
async def update_workspace_file(request: Request, path: str = Query(...)) -> dict:
    """Overwrite the content of a workspace file by relative path."""
    body = await request.body()

    using_sandbox: bool = getattr(request.app.state, "using_sandbox", False)
    sandbox_home: str | None = getattr(request.app.state, "sandbox_home", None)
    backend = getattr(request.app.state, "backend", None)

    _MIRROR_FILENAMES = {"AGENTS.md", "SOUL.md", "IDENTITY.md", "USER.md", "HEARTBEAT.md", "CRON.md"}

    if using_sandbox and backend is not None and sandbox_home:
        # Absolute paths (e.g. /home/daytona/PC/...) are used as-is; relative paths are under sandbox_home
        full_path = path if path.startswith("/") else f"{sandbox_home}/{path}"
        try:
            await asyncio.to_thread(backend.upload_files, [(full_path, body)])
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Sandbox upload failed: {exc}")
        # Mirror config and skills edits to local workspace (only for relative sandbox_home paths)
        if not path.startswith("/"):
            filename = path.split("/")[-1]
            if filename in _MIRROR_FILENAMES or path.startswith("skills/"):
                local_path = WORKSPACE / path
                local_path.parent.mkdir(parents=True, exist_ok=True)
                local_path.write_bytes(body)
        return {"saved": path}

    # --- Local filesystem ---
    try:
        target = (WORKSPACE / path).resolve()
        target.relative_to(WORKSPACE.resolve())
    except (ValueError, Exception):
        raise HTTPException(status_code=400, detail="Invalid path")
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    target.write_bytes(body)
    return {"saved": path}


@router.delete("/workspace/content")
async def delete_workspace_file(request: Request, path: str = Query(...)) -> dict:
    """Delete a workspace file by relative path."""
    using_sandbox: bool = getattr(request.app.state, "using_sandbox", False)
    sandbox_home: str | None = getattr(request.app.state, "sandbox_home", None)
    backend = getattr(request.app.state, "backend", None)

    if using_sandbox and backend is not None and sandbox_home:
        # Absolute paths (e.g. /home/daytona/PC/...) are used as-is; relative paths are under sandbox_home
        full_path = path if path.startswith("/") else f"{sandbox_home}/{path}"
        try:
            # DaytonaSandbox._sandbox is the raw Daytona Sandbox with fs.delete_file()
            raw_sandbox = getattr(backend, "_sandbox", None)
            if raw_sandbox is not None:
                await asyncio.to_thread(raw_sandbox.fs.delete_file, full_path)
            else:
                raise HTTPException(status_code=500, detail="Cannot delete: sandbox not accessible")
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Sandbox delete failed: {exc}")
        # Mirror deletion of skills/** to local workspace (only for relative sandbox_home paths)
        if not path.startswith("/") and path.startswith("skills/"):
            local_path = WORKSPACE / path
            if local_path.exists():
                local_path.unlink()
        return {"deleted": path}

    # --- Local filesystem ---
    try:
        target = (WORKSPACE / path).resolve()
        target.relative_to(WORKSPACE.resolve())
    except (ValueError, Exception):
        raise HTTPException(status_code=400, detail="Invalid path")
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    target.unlink()
    return {"deleted": path}


@router.post("/workspace/upload")
async def upload_workspace_files(
    request: Request,
    files: list[UploadFile] = File(...),
) -> dict:
    """Upload one or more files to the workspace (multipart/form-data)."""
    using_sandbox: bool = getattr(request.app.state, "using_sandbox", False)
    sandbox_home: str | None = getattr(request.app.state, "sandbox_home", None)
    backend = getattr(request.app.state, "backend", None)

    uploaded = []
    for upload in files:
        content = await upload.read()
        # Strip any path component from the filename for safety
        filename = Path(upload.filename or "upload").name

        if using_sandbox and backend is not None and sandbox_home:
            # Upload into the PC directory (mirrors the sandbox sidebar's file listing)
            pc_dir = str(PurePosixPath(sandbox_home).parent / "PC")
            full_path = f"{pc_dir}/{filename}"
            try:
                await asyncio.to_thread(backend.upload_files, [(full_path, content)])
            except Exception as exc:
                raise HTTPException(status_code=500, detail=f"Sandbox upload failed: {exc}")
        else:
            target = (WORKSPACE / filename).resolve()
            try:
                target.relative_to(WORKSPACE.resolve())
            except ValueError:
                raise HTTPException(status_code=400, detail="Invalid path")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)

        uploaded.append(filename)

    return {"uploaded": uploaded}


@router.post("/workspace/sync")
async def sync_workspace_from_sandbox() -> dict:
    """Manually pull the latest skills + memory files from the sandbox to local disk.

    Returns a diagnostic report: sandbox mode, files found, files written, errors.
    """
    from agent import sync_memory_from_sandbox as _sync
    report = await _sync()
    return report


@router.get("/notifications/stream")
async def notifications_stream() -> None:
    """Long-lived SSE stream for server-initiated push notifications.

    Heartbeat and cron jobs push messages here; the frontend listens via
    EventSource and displays them as dismissable banners.
    Keepalive comments are sent every 25 s to prevent proxy timeouts.
    """
    from notifications import subscribe, unsubscribe

    q = subscribe()

    async def _gen() -> AsyncGenerator[str, None]:
        try:
            while True:
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=25)
                    yield f"data: {json.dumps(msg)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        except asyncio.CancelledError:
            pass
        finally:
            unsubscribe(q)

    return sse_response(_gen())


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    return HealthResponse(status="ok")
