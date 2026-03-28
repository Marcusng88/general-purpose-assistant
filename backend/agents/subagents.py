"""Subagent definitions.

The main agent delegates any self-contained task to `agent` —
a generic subagent with the same capabilities (web search, code execution).
Multiple instances can be invoked in parallel for independent subtasks.
"""

from config import get_settings
from services.sandbox import SKILLS_DIR, USING_SANDBOX
from tools import web_search

_settings = get_settings()

if USING_SANDBOX:
    _tools = [web_search]
else:
    from tools import run_code, run_script
    _tools = [web_search, run_code, run_script]

agent = {
    "name": "agent",
    "description": (
        "A general-purpose sub-agent with the same capabilities as the main agent. "
        "Delegate any self-contained task to it: research, coding, writing, analysis, etc. "
        "Pass the full task description as input. "
        "Invoke multiple instances in parallel for independent subtasks."
    ),
    "system_prompt": (
        "You are a capable general-purpose assistant. "
        "Complete the task you are given fully and return the result. "
        "Go straight to the result — do not narrate your process."
    ),
    "tools": _tools,
    "skills": [SKILLS_DIR],
}

# Used by services/streaming.py to identify subagent tool events
SUBAGENT_NAMES: set[str] = {agent["name"]}
