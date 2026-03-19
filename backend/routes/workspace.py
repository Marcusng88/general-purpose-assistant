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


@router.get("")
async def list_workspace_files(sb: SandboxDep) -> dict:
    """List all files in the sandbox's PC directory (or local workspace in non-sandbox mode)."""
    if sb.using_sandbox and sb.backend is not None and sb.sandbox_home:
        pc_dir = str(PurePosixPath(sb.sandbox_home).parent / "PC")
        try:
            file_infos = await asyncio.to_thread(sb.backend.glob_info, "**/*", pc_dir)
        except Exception:
            return {"files": []}
        files = []
        for fi in file_infos:
            if fi.get("is_dir"):
                continue
            abs_path: str = fi["path"]
            name = PurePosixPath(abs_path).name
            if not name:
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
    """List all markdown (.md) files in the agent's workspace (config / memory files)."""
    if sb.using_sandbox and sb.backend is not None and sb.sandbox_home:
        try:
            file_infos = await asyncio.to_thread(sb.backend.glob_info, "**/*.md", sb.sandbox_home)
        except Exception:
            return {"files": []}
        files = []
        for fi in file_infos:
            if fi.get("is_dir"):
                continue
            full_path: str = fi["path"]
            rel = full_path.removeprefix(sb.sandbox_home).lstrip("/")
            if not rel:
                continue
            parts = PurePosixPath(rel).parts
            files.append({"path": rel, "name": parts[-1]})
        return {"files": sorted(files, key=lambda f: f["path"])}

    files = []
    if WORKSPACE.exists():
        for path in sorted(WORKSPACE.rglob("*.md")):
            if not path.is_file():
                continue
            rel = path.relative_to(WORKSPACE)
            files.append({"path": rel.as_posix(), "name": path.name})
    return {"files": files}


@router.get("/content")
async def get_workspace_file(sb: SandboxDep, path: str = Query(...)) -> Response:
    """Return the raw bytes of a workspace file by relative path."""
    if sb.using_sandbox and sb.backend is not None and sb.sandbox_home:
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

    try:
        target = (WORKSPACE / path).resolve()
        target.relative_to(WORKSPACE.resolve())
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid path")
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    content = target.read_bytes()
    mime, _ = mimetypes.guess_type(str(target))
    return Response(content=content, media_type=mime or "application/octet-stream")


@router.put("/content")
async def update_workspace_file(request: Request, sb: SandboxDep, path: str = Query(...)) -> dict:
    """Overwrite the content of a workspace file by relative path."""
    body = await request.body()

    if sb.using_sandbox and sb.backend is not None and sb.sandbox_home:
        full_path = path if path.startswith("/") else f"{sb.sandbox_home}/{path}"
        try:
            await asyncio.to_thread(sb.backend.upload_files, [(full_path, body)])
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Sandbox upload failed: {exc}")
        # Mirror config and skills edits to local workspace (only for relative sandbox_home paths)
        if not path.startswith("/"):
            filename = path.split("/")[-1]
            if filename in _MIRROR_FILENAMES or path.startswith("skills/"):
                local_path = WORKSPACE / path
                local_path.parent.mkdir(parents=True, exist_ok=True)
                local_path.write_bytes(body)
        return {"saved": path}

    try:
        target = (WORKSPACE / path).resolve()
        target.relative_to(WORKSPACE.resolve())
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid path")
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    target.write_bytes(body)
    return {"saved": path}


@router.delete("/content")
async def delete_workspace_file(sb: SandboxDep, path: str = Query(...)) -> dict:
    """Delete a workspace file by relative path."""
    if sb.using_sandbox and sb.backend is not None and sb.sandbox_home:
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
        # Mirror deletion of skills/** to local workspace
        if not path.startswith("/") and path.startswith("skills/"):
            local_path = WORKSPACE / path
            if local_path.exists():
                local_path.unlink()
        return {"deleted": path}

    try:
        target = (WORKSPACE / path).resolve()
        target.relative_to(WORKSPACE.resolve())
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid path")
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    target.unlink()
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
    """Manually pull the latest skills + memory files from the sandbox to local disk."""
    from agent import sync_memory_from_sandbox as _sync
    return await _sync()
