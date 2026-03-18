"""One-shot utility: wipe the sandbox workspace and re-upload workspace-template/.

Usage (from backend/):
    uv run python reset_sandbox.py

What it does:
  1. Connects to the Daytona sandbox (reads DAYTONA_API_KEY from .env)
  2. Deletes everything under SANDBOX_HOME
  3. Uploads every file from workspace-template/ to SANDBOX_HOME
"""

import sys
from pathlib import Path

# ── Resolve paths ──────────────────────────────────────────────────────────────

BACKEND_DIR = Path(__file__).parent
TEMPLATE_DIR = BACKEND_DIR / "workspace-template"

if not TEMPLATE_DIR.exists():
    print(f"[reset] ERROR: workspace-template not found at {TEMPLATE_DIR}", file=sys.stderr)
    sys.exit(1)

# ── Import sandbox (triggers Daytona connection) ───────────────────────────────

print("[reset] Connecting to sandbox…")
try:
    from sandbox import backend, RAW_SANDBOX, SANDBOX_HOME, USING_SANDBOX
except ImportError as exc:
    print(f"[reset] ERROR importing sandbox: {exc}", file=sys.stderr)
    sys.exit(1)

if not USING_SANDBOX:
    print("[reset] Not using a sandbox (DAYTONA_API_KEY not set). Nothing to do.")
    sys.exit(0)

print(f"[reset] Sandbox home: {SANDBOX_HOME}")

# ── Step 1: Delete all files under SANDBOX_HOME ────────────────────────────────

print(f"[reset] Deleting all files in {SANDBOX_HOME}…")
try:
    result = RAW_SANDBOX.process.exec(f"find {SANDBOX_HOME} -mindepth 1 -delete")
    print(f"[reset] Delete result: {(result.result or '').strip() or 'ok'}")
except Exception as exc:
    print(f"[reset] ERROR deleting sandbox files: {exc}", file=sys.stderr)
    sys.exit(1)

# ── Step 2: Collect template files ────────────────────────────────────────────

template_files = [f for f in TEMPLATE_DIR.rglob("*") if f.is_file()]
print(f"[reset] Found {len(template_files)} files in workspace-template/")

upload_list: list[tuple[str, bytes]] = []
for f in template_files:
    rel = f.relative_to(TEMPLATE_DIR).as_posix()
    dest = f"{SANDBOX_HOME}/{rel}"
    upload_list.append((dest, f.read_bytes()))

# ── Step 3: Upload ─────────────────────────────────────────────────────────────

print(f"[reset] Uploading {len(upload_list)} files to {SANDBOX_HOME}…")
try:
    backend.upload_files(upload_list)
except Exception as exc:
    print(f"[reset] ERROR uploading files: {exc}", file=sys.stderr)
    sys.exit(1)

print("[reset] Done. Sandbox workspace reset to clean template state.")
for dest, _ in upload_list:
    rel = dest.removeprefix(SANDBOX_HOME).lstrip("/")
    print(f"  + {rel}")
