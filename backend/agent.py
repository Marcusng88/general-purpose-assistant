import os
from pathlib import Path

from deepagents import create_deep_agent, MemoryMiddleware
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.store.memory import InMemoryStore

from config import get_settings
from tools import web_search
from subagents import research_agent, code_agent, writing_agent

settings = get_settings()

# ---------------------------------------------------------------------------
# Backend — Daytona sandbox (remote, isolated) or local filesystem fallback
# ---------------------------------------------------------------------------

if settings.daytona_api_key:
    from daytona import Daytona, DaytonaConfig
    from langchain_daytona import DaytonaSandbox

    _daytona = Daytona(config=DaytonaConfig(api_key=settings.daytona_api_key))
    _sandbox = _daytona.create()
    backend = DaytonaSandbox(sandbox=_sandbox)
    _using_sandbox = True
else:
    # No Daytona key yet — fall back to local filesystem jail
    from deepagents.backends.filesystem import FilesystemBackend

    _WORKSPACE = str(Path(__file__).parent / "workspace")
    backend = FilesystemBackend(root_dir=_WORKSPACE, virtual_mode=True)
    _using_sandbox = False

# ---------------------------------------------------------------------------
# Persistence — SQLite checkpointer (survives restarts)
# ---------------------------------------------------------------------------

import sqlite3
from langgraph.checkpoint.sqlite import SqliteSaver

_DB_PATH = Path(__file__).parent / "checkpoints.db"
_conn = sqlite3.connect(str(_DB_PATH), check_same_thread=False)
checkpointer = SqliteSaver(_conn)

# ---------------------------------------------------------------------------
# Store
# ---------------------------------------------------------------------------

store = InMemoryStore()

# ---------------------------------------------------------------------------
# Memory middleware — reads AGENTS.md + SOUL.md from workspace
# ---------------------------------------------------------------------------

middleware = MemoryMiddleware(
    backend=backend,
    sources=[
        "AGENTS.md",
        "SOUL.md",
    ],
)

# ---------------------------------------------------------------------------
# Model
# ---------------------------------------------------------------------------

model = ChatGoogleGenerativeAI(
    model="gemini-3.1-flash-lite-preview",
    google_api_key=settings.google_api_key,
    streaming=True,
)

# ---------------------------------------------------------------------------
# Agent tools — web_search only; sandbox provides execute + filesystem tools
# automatically. run_code / run_script only added as fallback without sandbox.
# ---------------------------------------------------------------------------

if _using_sandbox:
    _tools = [web_search]
else:
    from tools import run_code, run_script
    _tools = [web_search, run_code, run_script]

# ---------------------------------------------------------------------------
# Agent
# ---------------------------------------------------------------------------

agent = create_deep_agent(
    model=model,
    system_prompt=(
        "You are a general-purpose assistant with a soul. Follow AGENTS.md. "
        "CRITICAL RULES: "
        "(1) Never narrate your internal process — do not write 'I will...', 'I've started...', 'My next step is...' in your response. Go straight to the result. "
        "(2) write_todos is for complex multi-step tasks ONLY (3+ distinct phases). "
        "NEVER call write_todos for: visualizations, simple questions, single-step tasks, or anything you can do in one action. "
        "After any write_todos call, you MUST immediately take the NEXT action — never stop after write_todos. "
        "(3) VISUALIZATION CAPABILITY: You CAN and MUST create diagrams, charts, and visual outputs by emitting artifact tags directly in your response text. "
        "For diagrams/flowcharts/architecture: output <artifact type=\"svg\" title=\"...\"><svg ...>...</svg></artifact>. "
        "For charts/interactive visuals: output <artifact type=\"html\" title=\"...\"><!DOCTYPE html>...</artifact>. "
        "NEVER say you cannot create visualizations. Load the svg-artifact or html-artifact skill first, then emit the artifact tag. "
        "The artifact tags are parsed by the system and rendered as visual output in the UI — this IS how you create visuals. "
        "(4) For any visualization request: skip write_todos entirely. Immediately load the skill, then produce the artifact. "
    ),
    tools=_tools,
    middleware=[middleware],
    subagents=[research_agent, code_agent, writing_agent],
    skills=["skills/"],
    backend=backend,
    store=store,
    checkpointer=checkpointer,
)
