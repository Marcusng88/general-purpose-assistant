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

_DATE = datetime.date.today().isoformat()

_SYSTEM_PROMPT = (
    f"You are a general-purpose assistant with a soul. Follow AGENTS.md. Today's date is {_DATE}. "
    "CRITICAL RULES: "
    "(1) Never narrate your internal process — do not write 'I will...', 'I've started...', "
    "'My next step is...' in your response. Go straight to the result. "
    "(2) write_todos is for complex multi-step tasks ONLY (3+ distinct phases). "
    "NEVER call write_todos for: visualizations, simple questions, single-step tasks, "
    "or anything you can do in one action. "
    "After any write_todos call, you MUST immediately take the NEXT action — never stop after write_todos. "
    "(3) VISUALIZATION CAPABILITY: You CAN and MUST create diagrams, charts, and visual outputs "
    "by emitting artifact tags directly in your response text. "
    "For diagrams/flowcharts/architecture: output <artifact type=\"svg\" title=\"...\"><svg ...>...</svg></artifact>. "
    "For charts/interactive visuals: output <artifact type=\"html\" title=\"...\"><!DOCTYPE html>...</artifact>. "
    "NEVER say you cannot create visualizations. Load the svg-artifact or html-artifact skill first, "
    "then emit the artifact tag. "
    "The artifact tags are parsed by the system and rendered as visual output in the UI. "
    "(4) For any visualization request: skip write_todos entirely. Immediately load the skill, then produce the artifact."
)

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

_SYNC_FILENAMES = ["AGENTS.md", "SOUL.md"]


async def sync_memory_to_sandbox() -> None:
    """Push AGENTS.md, SOUL.md, and skills/ from local → sandbox before each request."""
    if not USING_SANDBOX:
        return

    files: list[tuple[str, bytes]] = []

    for filename in _SYNC_FILENAMES:
        local = LOCAL_WORKSPACE / filename
        if local.exists():
            files.append((f"{SANDBOX_HOME}/{filename}", local.read_bytes()))

    skills_local = LOCAL_WORKSPACE / "skills"
    if skills_local.exists():
        for f in skills_local.rglob("*"):
            if f.is_file():
                rel = f.relative_to(LOCAL_WORKSPACE).as_posix()
                files.append((f"{SANDBOX_HOME}/{rel}", f.read_bytes()))

    if files:
        try:
            await asyncio.to_thread(backend.upload_files, files)
        except Exception:
            pass


async def sync_memory_from_sandbox() -> dict:
    """Pull AGENTS.md, SOUL.md, and skills/ from sandbox → local after each response."""
    report: dict = {
        "sandbox": USING_SANDBOX,
        "memory": [],
        "skills_found": [],
        "skills_written": [],
        "errors": [],
    }

    if not USING_SANDBOX:
        return report

    # --- memory files ---
    for filename in _SYNC_FILENAMES:
        sandbox_path = f"{SANDBOX_HOME}/{filename}"
        local_path   = LOCAL_WORKSPACE / filename
        try:
            results = await asyncio.to_thread(backend.download_files, [sandbox_path])
            if results and results[0].content is not None:
                content: bytes = results[0].content
                if not local_path.exists() or local_path.read_bytes() != content:
                    local_path.write_bytes(content)
                    report["memory"].append(filename)
        except Exception as exc:
            report["errors"].append(f"{filename}: {exc}")

    # --- skills directory ---
    try:
        file_infos = await asyncio.to_thread(
            backend.glob_info, "**/*", f"{SANDBOX_HOME}/skills"
        )
        for fi in file_infos:
            if fi.get("is_dir"):
                continue
            full_path: str = fi["path"]
            rel = full_path.removeprefix(SANDBOX_HOME).lstrip("/")
            report["skills_found"].append(rel)
            local_path = LOCAL_WORKSPACE / rel
            try:
                results = await asyncio.to_thread(backend.download_files, [full_path])
                if results and results[0].content is not None:
                    content = results[0].content
                    if not local_path.exists() or local_path.read_bytes() != content:
                        local_path.parent.mkdir(parents=True, exist_ok=True)
                        local_path.write_bytes(content)
                        report["skills_written"].append(rel)
            except Exception as exc:
                report["errors"].append(f"{rel}: {exc}")
    except Exception as exc:
        report["errors"].append(f"skills glob failed: {exc}")

    return report
