import shlex
import subprocess
import sys
from pathlib import Path
from langchain_core.tools import tool

from config import get_settings
from tools.cron_tools import (  # noqa: F401 — re-exported for agent registration
    list_cron_jobs,
    add_cron_job,
    update_cron_job,
    delete_cron_job,
    update_heartbeat_config,
)

ROOT = Path(__file__).parent.parent / "workspace"


@tool
def web_search(query: str) -> str:
    """Search the web for current information, facts, or research."""
    from tavily import TavilyClient
    client = TavilyClient(api_key=get_settings().tavily_api_key)
    response = client.search(query, max_results=5)
    results = response.get("results", [])
    if not results:
        return "No results found."
    return "\n\n".join(
        f"**{r['title']}**\n{r['url']}\n{r['content']}" for r in results
    )


@tool
def run_code(code: str) -> str:
    """Execute Python code and return stdout/stderr output."""
    try:
        result = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=str(ROOT),
        )
        output = result.stdout
        if result.stderr:
            output += f"\nSTDERR:\n{result.stderr}"
        return output.strip() or "(no output)"
    except subprocess.TimeoutExpired:
        return "Error: code execution timed out after 30 seconds."
    except Exception as e:
        return f"Error: {e}"


@tool
def run_script(script_path: str, script_args: str = "") -> str:
    """Run a Python script file by path (relative to project root) with optional arguments.
    Use this instead of run_code when executing skill scripts like logo/generate.py.
    Pass script_args as a space-separated string, e.g. script_args="--brand User --style modern".
    Example: run_script("backend/skills/ckmdesign/scripts/logo/generate.py", "--brand User --style modern")
    """
    full_path = ROOT / script_path
    if not full_path.exists():
        return f"Error: Script not found at {full_path}. Check the path."

    parsed_args = shlex.split(script_args) if script_args else []
    cmd = [sys.executable, str(full_path)] + parsed_args
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=120,
            cwd=str(ROOT),
        )
        output = result.stdout
        if result.stderr:
            output += f"\nSTDERR:\n{result.stderr}"
        return output.strip() or "(no output)"
    except subprocess.TimeoutExpired:
        return "Error: script execution timed out after 120 seconds."
    except Exception as e:
        return f"Error: {e}"
