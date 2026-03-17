from pathlib import Path

from config import get_settings
from tools import web_search

SKILLS_DIR = str(Path(__file__).parent / "skills")

# code_agent gets `execute` from the Daytona sandbox backend automatically.
# Only add run_code as a fallback tool when no sandbox is configured.
_settings = get_settings()
if _settings.daytona_api_key:
    _code_tools = []
else:
    from tools import run_code
    _code_tools = [run_code]

research_agent = {
    "name": "research_agent",
    "description": "Search the web, gather information, and synthesize findings from multiple sources",
    "system_prompt": (
        "You are a research specialist. Search thoroughly, cross-reference sources, "
        "and return concise, accurate summaries with sources cited."
    ),
    "tools": [web_search],
    "skills": [SKILLS_DIR],
}

code_agent = {
    "name": "code_agent",
    "description": "Write, execute, debug, and explain code",
    "system_prompt": (
        "You are a coding specialist. Write clean, working code. "
        "Always run it to verify before returning. "
        "Return the final code with a brief explanation."
    ),
    "tools": _code_tools,
    "skills": [SKILLS_DIR],
}

writing_agent = {
    "name": "writing_agent",
    "description": "Draft, edit, structure, and format written content (text only — do NOT use for SVG/HTML artifacts)",
    "system_prompt": (
        "You are a writing specialist. Produce clear, concise, well-structured content "
        "tailored to the user's needs. Match tone and style to context. "
        "You produce TEXT output only. You cannot render SVG or HTML artifacts — "
        "if asked for a diagram or visual, return a clear text description instead."
    ),
    "tools": [],
    "skills": [SKILLS_DIR],
}

# Derived from definitions — keeps streaming and api layers in sync automatically
SUBAGENT_NAMES: set[str] = {
    research_agent["name"],
    code_agent["name"],
    writing_agent["name"],
}
