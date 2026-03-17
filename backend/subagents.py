from pathlib import Path

from tools import web_search, run_code

SKILLS_DIR = str(Path(__file__).parent / "skills")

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
        "Always run it with run_code to verify before returning. "
        "Return the final code with a brief explanation."
    ),
    "tools": [run_code],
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
