"""Agent definition.

build_agent(checkpointer) — constructs the deep agent (called by app/api.py lifespan).
"""

import datetime
import logging

from deepagents import create_deep_agent, MemoryMiddleware
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.store.memory import InMemoryStore

from config import get_settings
from services.sandbox import (
    backend,
    DAYTONA_BACKEND,
    LOCAL_WORKSPACE,
    MEMORY_SOURCES,
    SKILLS_DIR,
    USING_SANDBOX,
    SANDBOX_HOME,
)
from agents.subagents import agent as subagent
from tools import (
    web_search,
    list_cron_jobs,
    add_cron_job,
    update_cron_job,
    delete_cron_job,
    update_heartbeat_config,
)

log      = logging.getLogger(__name__)
settings = get_settings()

# ── Model ──────────────────────────────────────────────────────────────────────

model = ChatGoogleGenerativeAI(
    model="gemini-3.1-flash-lite-preview",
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

_CRON_TOOLS = [list_cron_jobs, add_cron_job, update_cron_job, delete_cron_job, update_heartbeat_config]

if USING_SANDBOX:
    _tools = [web_search] + _CRON_TOOLS
else:
    from tools import run_code, run_script
    _tools = [web_search, run_code, run_script] + _CRON_TOOLS

# ── System prompt ──────────────────────────────────────────────────────────────

_MYT = datetime.timezone(datetime.timedelta(hours=8))
_DATETIME = datetime.datetime.now(_MYT).strftime("%Y-%m-%d %H:%M:%S MYT")

_SYSTEM_PROMPT = f"""You are a general-purpose autonomous assistant. Current datetime is {_DATETIME}.

Your identity, preferences, and behavioural guidelines are pre-loaded from your memory files — you do not need to read them manually. Always use absolute paths starting with `/` when accessing workspace files (e.g. `/core/AGENTS.md`, `/memory/daily/2026-03-28.md`).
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
