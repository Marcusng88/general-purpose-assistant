"""Agent definition and memory-sync helpers.

build_agent(checkpointer) — constructs the deep agent (called by api.py lifespan).
sync_memory_to_sandbox()  — push local edits → sandbox before each request.
sync_memory_from_sandbox()— pull sandbox state → local after each response.
"""

import asyncio
import datetime
import logging
from pathlib import Path

from deepagents import create_deep_agent, MemoryMiddleware
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.store.memory import InMemoryStore

from config import get_settings
from sandbox import (
    backend,
    LOCAL_WORKSPACE,
    MEMORY_SOURCES,
    SKILLS_DIR,
    USING_SANDBOX,
    SANDBOX_HOME,
)
from subagents import agent as subagent
from tools import web_search

log      = logging.getLogger(__name__)
settings = get_settings()
DB_PATH  = Path(__file__).parent / "checkpoints.db"

# ── Model ──────────────────────────────────────────────────────────────────────

model = ChatGoogleGenerativeAI(
    model="gemini-3-flash-preview",
    google_api_key=settings.google_api_key,
    streaming=True,
)

# ── Store & middleware ─────────────────────────────────────────────────────────

store = InMemoryStore()

middleware = MemoryMiddleware(
    backend=backend,
    sources=MEMORY_SOURCES,
)

# ── Tools ──────────────────────────────────────────────────────────────────────

if USING_SANDBOX:
    _tools = [web_search]
else:
    from tools import run_code, run_script
    _tools = [web_search, run_code, run_script]

# ── System prompt ──────────────────────────────────────────────────────────────

_MYT = datetime.timezone(datetime.timedelta(hours=8))
_DATETIME = datetime.datetime.now(_MYT).strftime("%Y-%m-%d %H:%M:%S MYT")

_SYSTEM_PROMPT = f"""You are a general-purpose autonomous assistant. Current datetime is {_DATETIME}.

Read core/AGENTS.md for your full identity, workspace layout, and behavioral guidelines.
"""

# ── Agent factory ──────────────────────────────────────────────────────────────

def build_agent(checkpointer):
    return create_deep_agent(
        model=model,
        system_prompt=_SYSTEM_PROMPT,
        tools=_tools,
        middleware=[middleware],
        subagents=[subagent],
        skills=[SKILLS_DIR],
        backend=backend,
        store=store,
        checkpointer=checkpointer,
    )

# ── Memory-file sync helpers ───────────────────────────────────────────────────


async def sync_memory_to_sandbox() -> None:
    """Push all local workspace files → sandbox before each request."""
    if not USING_SANDBOX:
        return

    files: list[tuple[str, bytes]] = []

    for f in LOCAL_WORKSPACE.rglob("*"):
        if f.is_file():
            rel = f.relative_to(LOCAL_WORKSPACE).as_posix()
            files.append((f"{SANDBOX_HOME}/{rel}", f.read_bytes()))

    if files:
        try:
            await asyncio.to_thread(backend.upload_files, files)
        except Exception:
            pass


async def sync_memory_from_sandbox() -> dict:
    """Pull all sandbox workspace files → local, replacing local copies."""
    report: dict = {
        "sandbox": USING_SANDBOX,
        "files_found": [],
        "files_written": [],
        "errors": [],
    }

    if not USING_SANDBOX:
        return report

    try:
        file_infos = await asyncio.to_thread(
            backend.glob_info, "**/*", SANDBOX_HOME
        )
        for fi in file_infos:
            if fi.get("is_dir"):
                continue
            full_path: str = fi["path"]
            rel = full_path.removeprefix(SANDBOX_HOME).lstrip("/")
            if not rel:
                continue
            report["files_found"].append(rel)
            local_path = LOCAL_WORKSPACE / rel
            try:
                results = await asyncio.to_thread(backend.download_files, [full_path])
                if results and results[0].content is not None:
                    content: bytes = results[0].content
                    if not local_path.exists() or local_path.read_bytes() != content:
                        local_path.parent.mkdir(parents=True, exist_ok=True)
                        local_path.write_bytes(content)
                        report["files_written"].append(rel)
            except Exception as exc:
                report["errors"].append(f"{rel}: {exc}")
    except Exception as exc:
        report["errors"].append(f"sandbox glob failed: {exc}")

    return report
