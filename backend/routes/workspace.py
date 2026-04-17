"""Workspace file management endpoints (list, read, write, delete, upload, sync)."""

import asyncio
import mimetypes
from pathlib import Path, PurePosixPath

from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response

from routes.deps import SandboxDep

router = APIRouter(prefix="/workspace")

# backend/workspace/ — two levels up from routes/workspace.py
WORKSPACE = Path(__file__).resolve().parents[1] / "workspace"

# Agent-internal directories hidden from the user-facing file listing
_EXCLUDED_DIRS = {
    "core", "memory", "tasks", "planning", "reflection",
    "knowledge", "cron", "state", "skills",
}

# Config files that are mirrored to local disk when edited via sandbox
_MIRROR_FILENAMES = {"AGENTS.md", "SOUL.md", "IDENTITY.md", "USER.md", "HEARTBEAT.md", "CRON.md"}


def _is_excluded(parts: tuple[str, ...]) -> bool:
    """True if this path should be hidden from the workspace file listing."""
    if parts[0] in _EXCLUDED_DIRS:
        return True
    if parts[-1].endswith(".md"):
        return True
    return False


def _is_local_path(path: str) -> bool:
    """True if this path belongs to a memory/config directory (always stored locally)."""
    parts = PurePosixPath(path.lstrip("/")).parts
    return bool(parts) and parts[0] in _EXCLUDED_DIRS


@router.get("")
async def list_workspace_files(sb: SandboxDep) -> dict:
    """List all files in the sandbox's PC directory (or local workspace in non-sandbox mode)."""
    if sb.using_sandbox and sb.backend is not None and sb.sandbox_home:
        home_dir = str(PurePosixPath(sb.sandbox_home).parent)
        workspace_prefix = sb.sandbox_home.rstrip("/") + "/"
        try:
            file_infos = await asyncio.to_thread(sb.backend.glob_info, "**/*", home_dir)
        except Exception:
            return {"files": []}
        files = []
        for fi in file_infos:
            if fi.get("is_dir"):
                continue
            abs_path: str = fi["path"]
            # Exclude agent-internal workspace directory
            if abs_path.startswith(workspace_prefix) or abs_path == sb.sandbox_home:
                continue
            name = PurePosixPath(abs_path).name
            if not name or name.endswith(".md") or name.startswith("."):
                continue
            files.append({"path": abs_path, "name": name})
        return {"files": sorted(files, key=lambda f: f["path"])}

    files = []
    if WORKSPACE.exists():
        for path in sorted(WORKSPACE.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(WORKSPACE)
            if _is_excluded(rel.parts):
                continue
            files.append({"path": rel.as_posix(), "name": path.name})
    return {"files": files}


@router.get("/config")
async def list_config_files(sb: SandboxDep) -> dict:
    """List all markdown (.md) files in the agent's local workspace (memory/config files).

    Memory files are always stored on the local filesystem regardless of sandbox mode.
    """
    files = []
    if WORKSPACE.exists():
        for path in sorted(WORKSPACE.rglob("*.md")):
            if not path.is_file():
                continue
            rel = path.relative_to(WORKSPACE)
            files.append({"path": rel.as_posix(), "name": path.name})
    return {"files": files}


@router.post("/sandbox/clear")
async def clear_sandbox(sb: SandboxDep) -> dict:
    """Remove all files from the Daytona sandbox workspace (non-memory files)."""
    if not sb.using_sandbox:
        raise HTTPException(status_code=400, detail="Not in sandbox mode")
    from services.sandbox import clear_sandbox_files
    return await asyncio.to_thread(clear_sandbox_files)


@router.get("/content")
async def get_workspace_file(sb: SandboxDep, path: str = Query(...)) -> Response:
    """Return the raw bytes of a workspace file by relative path.

    Memory/config paths (core/, memory/, tasks/, …) are always read from the
    local filesystem.  Other paths are read from the Daytona sandbox when active.
    """
    # Memory dirs are always local
    if _is_local_path(path) or not (sb.using_sandbox and sb.backend is not None and sb.sandbox_home):
        try:
            target = (WORKSPACE / path.lstrip("/")).resolve()
            target.relative_to(WORKSPACE.resolve())
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid path")
        if not target.exists() or not target.is_file():
            raise HTTPException(status_code=404, detail="File not found")
        content = target.read_bytes()
        mime, _ = mimetypes.guess_type(str(target))
        return Response(content=content, media_type=mime or "application/octet-stream")

    full_path = path if path.startswith("/") else f"{sb.sandbox_home}/{path}"
    try:
        results = await asyncio.to_thread(sb.backend.download_files, [full_path])
    except Exception:
        raise HTTPException(status_code=500, detail="Sandbox download failed")
    if not results or results[0].content is None:
        raise HTTPException(status_code=404, detail="File not found in sandbox")
    content = results[0].content
    mime, _ = mimetypes.guess_type(path)
    return Response(content=content, media_type=mime or "application/octet-stream")


@router.put("/content")
async def update_workspace_file(request: Request, sb: SandboxDep, path: str = Query(...)) -> dict:
    """Overwrite the content of a workspace file by relative path.

    Memory/config paths are always written to the local filesystem.
    Other paths are written to the Daytona sandbox when active.
    """
    body = await request.body()

    # Memory dirs are always local
    if _is_local_path(path) or not (sb.using_sandbox and sb.backend is not None and sb.sandbox_home):
        try:
            target = (WORKSPACE / path.lstrip("/")).resolve()
            target.relative_to(WORKSPACE.resolve())
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid path")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)
        return {"saved": path}

    full_path = path if path.startswith("/") else f"{sb.sandbox_home}/{path}"
    try:
        await asyncio.to_thread(sb.backend.upload_files, [(full_path, body)])
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Sandbox upload failed: {exc}")
    return {"saved": path}


@router.delete("/content")
async def delete_workspace_file(sb: SandboxDep, path: str = Query(...)) -> dict:
    """Delete a workspace file by relative path.

    Memory/config paths are deleted from local disk; other paths from the sandbox.
    """
    # Memory dirs are always local
    if _is_local_path(path) or not (sb.using_sandbox and sb.backend is not None and sb.sandbox_home):
        try:
            target = (WORKSPACE / path.lstrip("/")).resolve()
            target.relative_to(WORKSPACE.resolve())
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid path")
        if not target.exists() or not target.is_file():
            raise HTTPException(status_code=404, detail="File not found")
        target.unlink()
        return {"deleted": path}

    full_path = path if path.startswith("/") else f"{sb.sandbox_home}/{path}"
    try:
        raw_sandbox = getattr(sb.backend, "_sandbox", None)
        if raw_sandbox is not None:
            await asyncio.to_thread(raw_sandbox.fs.delete_file, full_path)
        else:
            raise HTTPException(status_code=500, detail="Cannot delete: sandbox not accessible")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Sandbox delete failed: {exc}")
    return {"deleted": path}


@router.post("/upload")
async def upload_workspace_files(
    sb: SandboxDep,
    files: list[UploadFile] = File(...),
) -> dict:
    """Upload one or more files to the workspace (multipart/form-data)."""
    uploaded = []
    for upload in files:
        content = await upload.read()
        filename = Path(upload.filename or "upload").name  # strip any path component

        if sb.using_sandbox and sb.backend is not None and sb.sandbox_home:
            pc_dir = str(PurePosixPath(sb.sandbox_home).parent / "PC")
            full_path = f"{pc_dir}/{filename}"
            try:
                await asyncio.to_thread(sb.backend.upload_files, [(full_path, content)])
            except Exception as exc:
                raise HTTPException(status_code=500, detail=f"Sandbox upload failed: {exc}")
        else:
            target = (WORKSPACE / filename).resolve()
            try:
                target.relative_to(WORKSPACE.resolve())
            except ValueError:
                raise HTTPException(status_code=400, detail="Invalid path")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)

        uploaded.append(filename)

    return {"uploaded": uploaded}


@router.post("/sync")
async def sync_workspace_from_sandbox() -> dict:
    """No-op: memory files are always local with the CompositeBackend architecture."""
    return {"sandbox": False, "message": "Memory files are stored locally — no sync needed."}
