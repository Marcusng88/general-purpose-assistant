import asyncio
import base64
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

_LOCAL_WORKSPACE = Path(__file__).parent / "workspace"

if settings.daytona_api_key:
    from daytona import Daytona, DaytonaConfig, CreateSandboxBaseParams
    from langchain_daytona import DaytonaSandbox

    _SANDBOX_NAME = "gpa-sandbox"
    _daytona = Daytona(config=DaytonaConfig(api_key=settings.daytona_api_key))

    # API keys to inject into the sandbox environment
    _sandbox_env_vars = {
        "GEMINI_API_KEY": settings.google_api_key,
        "GOOGLE_API_KEY": settings.google_api_key,
        "TAVILY_API_KEY": settings.tavily_api_key,
    }

    def _inject_env_vars(sandbox, env_vars: dict[str, str]) -> None:
        """Write env vars into the sandbox shell profiles so every command can access them.

        Uses base64 to safely transport values with special characters.
        Writes to ~/.gpa_env and sources it from ~/.bashrc / ~/.profile.
        Idempotent: safe to call on every server start.
        """
        lines = "\n".join(f'export {k}="{v}"' for k, v in env_vars.items())
        encoded = base64.b64encode(lines.encode()).decode()
        # Overwrite the env file (handles updated key values)
        sandbox.process.exec(f"echo '{encoded}' | base64 -d > ~/.gpa_env")
        # Wire up sourcing from both shell profiles (idempotent)
        sandbox.process.exec(
            "grep -qF '. ~/.gpa_env' ~/.bashrc  || echo '. ~/.gpa_env' >> ~/.bashrc; "
            "grep -qF '. ~/.gpa_env' ~/.profile || echo '. ~/.gpa_env' >> ~/.profile"
        )

    def _get_or_create_sandbox():
        """Reconnect to the persistent sandbox or create it if it doesn't exist yet."""
        try:
            sb = _daytona.get(_SANDBOX_NAME)
            if getattr(sb, "state", None) not in ("started", "running"):
                sb.start()
                sb.wait_for_sandbox_start()
            return sb
        except Exception:
            return _daytona.create(
                CreateSandboxBaseParams(
                    name=_SANDBOX_NAME,
                    env_vars=_sandbox_env_vars,  # baked in at creation time
                    auto_stop_interval=0,         # never auto-stop
                    auto_archive_interval=0,       # use maximum archive interval
                )
            )

    class _EnvAwareDaytonaSandbox(DaytonaSandbox):
        """DaytonaSandbox that sources ~/.gpa_env before every executed command.

        Daytona sessions run as non-interactive sh — no startup files are sourced.
        Prepending `. ~/.gpa_env` ensures API keys and other env vars are always
        available to scripts run by the agent, regardless of shell startup state.
        """

        def execute(self, command: str, *, timeout: int | None = None):
            prefixed = f". ~/.gpa_env 2>/dev/null; {command}"
            return super().execute(prefixed, timeout=timeout)

    _sandbox = _get_or_create_sandbox()
    # Inject env vars into shell profiles on every start (handles reconnects too)
    _inject_env_vars(_sandbox, _sandbox_env_vars)
    backend = _EnvAwareDaytonaSandbox(sandbox=_sandbox)

    # Sync local workspace files to the sandbox so MemoryMiddleware and skills can read them
    _home = _sandbox.get_user_home_dir()
    _files = [
        (f"{_home}/{f.relative_to(_LOCAL_WORKSPACE).as_posix()}", f.read_bytes())
        for f in _LOCAL_WORKSPACE.rglob("*")
        if f.is_file()
    ]
    if _files:
        backend.upload_files(_files)

    # Absolute paths required by DaytonaSandbox.download_files / ls_info
    _memory_sources = [f"{_home}/AGENTS.md", f"{_home}/SOUL.md"]
    _skills_dir = f"{_home}/skills/"
    _using_sandbox = True
else:
    from deepagents.backends.filesystem import FilesystemBackend

    backend = FilesystemBackend(root_dir=str(_LOCAL_WORKSPACE), virtual_mode=False)
    # FilesystemBackend resolves relative paths from its root
    _memory_sources = ["AGENTS.md", "SOUL.md"]
    _skills_dir = "skills/"
    _using_sandbox = False
    _home = None

# ---------------------------------------------------------------------------
# Store & middleware
# ---------------------------------------------------------------------------

store = InMemoryStore()

middleware = MemoryMiddleware(
    backend=backend,
    sources=_memory_sources,
)

# ---------------------------------------------------------------------------
# Model
# ---------------------------------------------------------------------------

model = ChatGoogleGenerativeAI(
    model="gemini-3-flash-preview",
    google_api_key=settings.google_api_key,
    streaming=True,
)

# ---------------------------------------------------------------------------
# Tools — sandbox gives `execute` automatically; only add local tools as fallback
# ---------------------------------------------------------------------------

if _using_sandbox:
    _tools = [web_search]
else:
    from tools import run_code, run_script
    _tools = [web_search, run_code, run_script]

# ---------------------------------------------------------------------------
# Agent factory — checkpointer is injected by the lifespan (AsyncSqliteSaver)
# ---------------------------------------------------------------------------

DB_PATH = Path(__file__).parent / "checkpoints.db"

# Exported for the API layer to wire workspace endpoints through the correct backend
USING_SANDBOX: bool = _using_sandbox
SANDBOX_HOME: str | None = _home  # Absolute path in sandbox, None when using local FS

import datetime
DATE_TODAY = datetime.date.today().isoformat()  # for agents to have a notion of current date
_SYSTEM_PROMPT = (
    "You are a general-purpose assistant with a soul. Follow AGENTS.md. Today's date is {DATE_TODAY} "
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
)


def build_agent(checkpointer):
    return create_deep_agent(
        model=model,
        system_prompt=_SYSTEM_PROMPT,
        tools=_tools,
        middleware=[middleware],
        subagents=[research_agent, code_agent, writing_agent],
        skills=[_skills_dir],
        backend=backend,
        store=store,
        checkpointer=checkpointer,
    )


# ---------------------------------------------------------------------------
# Bidirectional memory-file sync helpers (AGENTS.md + SOUL.md)
# ---------------------------------------------------------------------------

_SYNC_FILENAMES = ["AGENTS.md", "SOUL.md"]


async def sync_memory_from_sandbox() -> None:
    """Pull AGENTS.md, SOUL.md, and the entire skills/ directory from sandbox → local.

    Called after each agent response so any agent-initiated edits (memory updates,
    new or modified skills) are reflected on the local filesystem immediately.
    """
    if not _using_sandbox:
        return

    # --- memory files ---
    for filename in _SYNC_FILENAMES:
        sandbox_path = f"{_home}/{filename}"
        local_path = _LOCAL_WORKSPACE / filename
        try:
            results = await asyncio.to_thread(backend.download_files, [sandbox_path])
            if results and results[0].content is not None:
                content: bytes = results[0].content
                if not local_path.exists() or local_path.read_bytes() != content:
                    local_path.write_bytes(content)
        except Exception:
            pass

    # --- skills directory ---
    try:
        file_infos = await asyncio.to_thread(backend.glob_info, "**/*", _home)
        for fi in file_infos:
            if fi.get("is_dir"):
                continue
            full_path: str = fi["path"]
            rel = full_path.removeprefix(_home).lstrip("/")
            if not rel.startswith("skills/"):
                continue
            local_path = _LOCAL_WORKSPACE / rel
            try:
                results = await asyncio.to_thread(backend.download_files, [full_path])
                if results and results[0].content is not None:
                    content = results[0].content
                    if not local_path.exists() or local_path.read_bytes() != content:
                        local_path.parent.mkdir(parents=True, exist_ok=True)
                        local_path.write_bytes(content)
            except Exception:
                pass
    except Exception:
        pass


async def sync_memory_to_sandbox() -> None:
    """Push AGENTS.md, SOUL.md, and the entire skills/ directory from local → sandbox.

    Called before each agent request so any user-made local edits (direct
    file saves, IDE changes, skill additions, etc.) are visible to the sandbox agent.
    """
    if not _using_sandbox:
        return

    files_to_upload = []

    # --- memory files ---
    for filename in _SYNC_FILENAMES:
        local_path = _LOCAL_WORKSPACE / filename
        if local_path.exists():
            files_to_upload.append((f"{_home}/{filename}", local_path.read_bytes()))

    # --- skills directory ---
    skills_local = _LOCAL_WORKSPACE / "skills"
    if skills_local.exists():
        for local_file in skills_local.rglob("*"):
            if local_file.is_file():
                rel = local_file.relative_to(_LOCAL_WORKSPACE)
                files_to_upload.append((f"{_home}/{rel.as_posix()}", local_file.read_bytes()))

    if files_to_upload:
        try:
            await asyncio.to_thread(backend.upload_files, files_to_upload)
        except Exception:
            pass
