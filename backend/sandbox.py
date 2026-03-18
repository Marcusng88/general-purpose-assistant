"""Backend / sandbox initialisation.

Selects between a remote Daytona sandbox and a local FilesystemBackend
depending on whether DAYTONA_API_KEY is set.

Exports
-------
backend          — the active backend (DaytonaSandbox or FilesystemBackend)
LOCAL_WORKSPACE  — absolute Path to backend/workspace/
MEMORY_SOURCES   — list of paths for MemoryMiddleware to load
SKILLS_DIR       — path to the skills directory (sandbox or local)
USING_SANDBOX    — True when Daytona is active
SANDBOX_HOME     — agent CWD inside the sandbox (None in local mode)
"""

import base64
from pathlib import Path

from config import get_settings

settings = get_settings()

LOCAL_WORKSPACE = Path(__file__).parent / "workspace"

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

    backend     = _EnvAwareDaytonaSandbox(sandbox=_raw_sandbox)
    RAW_SANDBOX = _raw_sandbox  # exposed for utility scripts (e.g. reset_sandbox.py)

    # Seed the sandbox with local workspace files so MemoryMiddleware can read them.
    _seed_files = [
        (f"{_workspace}/{f.relative_to(LOCAL_WORKSPACE).as_posix()}", f.read_bytes())
        for f in LOCAL_WORKSPACE.rglob("*")
        if f.is_file()
    ]
    if _seed_files:
        backend.upload_files(_seed_files)

    MEMORY_SOURCES = [
        f"{_workspace}/core/AGENTS.md",
        f"{_workspace}/core/SOUL.md",
        f"{_workspace}/core/IDENTITY.md",
        f"{_workspace}/core/USER.md",
        f"{_workspace}/core/HEARTBEAT.md",
        f"{_workspace}/core/CRON.md",
    ]
    SKILLS_DIR     = f"{_workspace}/skills/"
    USING_SANDBOX  = True
    SANDBOX_HOME   = _workspace

# ── Local filesystem fallback ─────────────────────────────────────────────────

else:
    from deepagents.backends.filesystem import FilesystemBackend

    backend       = FilesystemBackend(root_dir=str(LOCAL_WORKSPACE), virtual_mode=False)
    MEMORY_SOURCES = [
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
