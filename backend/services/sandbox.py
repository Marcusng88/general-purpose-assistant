"""Backend / sandbox initialisation.

Selects between a remote Daytona sandbox (CompositeBackend) and a local
FilesystemBackend depending on whether DAYTONA_API_KEY is set.

In Daytona mode a CompositeBackend is used:
  - Memory/config directories (/core/, /memory/, /tasks/, …) → local FilesystemBackend
  - All other paths (code, created files)                    → DaytonaSandbox

Exports
-------
backend          — CompositeBackend (Daytona) or FilesystemBackend (local)
DAYTONA_BACKEND  — raw DaytonaSandbox instance (None in local mode)
LOCAL_WORKSPACE  — absolute Path to backend/workspace/
MEMORY_SOURCES   — virtual paths for MemoryMiddleware
SKILLS_DIR       — virtual path to skills directory
USING_SANDBOX    — True when Daytona is active
SANDBOX_HOME     — agent CWD inside the sandbox (None in local mode)
"""

import base64
from pathlib import Path

from deepagents.backends import CompositeBackend
from deepagents.backends.filesystem import FilesystemBackend
from config import get_settings

settings = get_settings()

LOCAL_WORKSPACE = Path(__file__).parent.parent / "workspace"

# Directories whose files live on local disk (memory, config, skills)
_LOCAL_DIRS = [
    "core", "memory", "tasks", "planning",
    "reflection", "knowledge", "cron", "state", "skills",
]

# ── Daytona sandbox ────────────────────────────────────────────────────────────

if settings.daytona_api_key:
    from daytona import Daytona, DaytonaConfig, CreateSandboxBaseParams
    from langchain_daytona import DaytonaSandbox

    _SANDBOX_NAME = "gpa-sandbox"
    _daytona = Daytona(config=DaytonaConfig(api_key=settings.daytona_api_key))

    _sandbox_env_vars = {
        "GEMINI_API_KEY": settings.google_api_key,
        "GOOGLE_API_KEY": settings.google_api_key,
        "TAVILY_API_KEY": settings.tavily_api_key,
    }

    def _inject_env_vars(sandbox, env_vars: dict[str, str]) -> None:
        """Write env vars into the sandbox shell profiles (idempotent)."""
        lines = "\n".join(f'export {k}="{v}"' for k, v in env_vars.items())
        encoded = base64.b64encode(lines.encode()).decode()
        sandbox.process.exec(f"echo '{encoded}' | base64 -d > ~/.gpa_env")
        sandbox.process.exec(
            "grep -qF '. ~/.gpa_env' ~/.bashrc  || echo '. ~/.gpa_env' >> ~/.bashrc; "
            "grep -qF '. ~/.gpa_env' ~/.profile || echo '. ~/.gpa_env' >> ~/.profile"
        )

    def _get_or_create_sandbox():
        """Reconnect to the persistent sandbox or create it if needed."""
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
                    env_vars=_sandbox_env_vars,
                    auto_stop_interval=0,
                    auto_archive_interval=0,
                )
            )

    class _EnvAwareDaytonaSandbox(DaytonaSandbox):
        """Sources ~/.gpa_env before every command so API keys are always available."""

        def execute(self, command: str, *, timeout: int | None = None):
            return super().execute(f". ~/.gpa_env 2>/dev/null; {command}", timeout=timeout)

    _raw_sandbox = _get_or_create_sandbox()
    _inject_env_vars(_raw_sandbox, _sandbox_env_vars)

    _home = _raw_sandbox.get_user_home_dir()
    try:
        _cwd = (_raw_sandbox.process.exec("pwd").result or "").strip()
        _workspace = _cwd or f"{_home}/workspace"
    except Exception:
        _workspace = f"{_home}/workspace"

    print(f"[sandbox] home={_home!r}  workspace={_workspace!r}")

    # ── CompositeBackend ───────────────────────────────────────────────────────
    # Memory/config dirs → local FilesystemBackend (each rooted at its own subdir
    # so that the stripped prefix resolves correctly, e.g.:
    #   virtual path  /core/AGENTS.md
    #   strip prefix  /core/           → AGENTS.md
    #   FilesystemBackend root_dir=…/workspace/core/ → …/workspace/core/AGENTS.md ✓

    _daytona_backend = _EnvAwareDaytonaSandbox(sandbox=_raw_sandbox)
    RAW_SANDBOX = _raw_sandbox  # exposed for utility scripts (e.g. reset_sandbox.py)

    _local_routes: dict[str, FilesystemBackend] = {
        f"/{d}/": FilesystemBackend(
            root_dir=str(LOCAL_WORKSPACE / d), virtual_mode=True
        )
        for d in _LOCAL_DIRS
    }

    backend = CompositeBackend(
        default=_daytona_backend,
        routes=_local_routes,
    )

    DAYTONA_BACKEND = _daytona_backend

    MEMORY_SOURCES = [
        "/core/AGENTS.md",
        "/core/SOUL.md",
        "/core/IDENTITY.md",
        "/core/USER.md",
        "/core/HEARTBEAT.md",
        "/core/CRON.md",
    ]
    SKILLS_DIR    = "/skills/"
    USING_SANDBOX = True
    SANDBOX_HOME  = _workspace

    def clear_sandbox_files() -> dict:
        """Remove all user-created files from the Daytona sandbox home directory.

        Everything under the user home (_home) is deleted except the agent's
        internal workspace subdirectory (_workspace), which contains agent memory
        and config files that are actually stored on local disk via CompositeBackend.
        """
        from pathlib import PurePosixPath as _PPP
        workspace_name = _PPP(_workspace).name
        try:
            result = _raw_sandbox.process.exec(
                f'find {_home} -mindepth 1 -maxdepth 1 ! -name "{workspace_name}" -exec rm -rf {{}} + 2>&1; echo CLEARED'
            )
            return {"cleared": True, "output": (result.result or "").strip()}
        except Exception as exc:
            return {"cleared": False, "error": str(exc)}

# ── Local filesystem fallback ─────────────────────────────────────────────────

else:
    backend         = FilesystemBackend(root_dir=str(LOCAL_WORKSPACE), virtual_mode=True)
    DAYTONA_BACKEND = None
    RAW_SANDBOX     = None
    MEMORY_SOURCES  = [
        "core/AGENTS.md",
        "core/SOUL.md",
        "core/IDENTITY.md",
        "core/USER.md",
        "core/HEARTBEAT.md",
        "core/CRON.md",
    ]
    SKILLS_DIR     = "skills/"
    USING_SANDBOX  = False
    SANDBOX_HOME   = None

    def clear_sandbox_files() -> dict:
        """No-op in local mode."""
        return {"cleared": False, "error": "Not in sandbox mode"}
