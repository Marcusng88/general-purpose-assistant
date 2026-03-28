"""Cron and heartbeat management tools for the agent.

The agent uses these tools to list, add, update, and delete scheduled jobs.
Every mutating operation also syncs the workspace .md files so they remain
the authoritative source of truth on restart.

Protected rules:
  - The 'heartbeat' job cannot be deleted.
  - The heartbeat interval cannot be set below MIN_HEARTBEAT_MINUTES (20).
  - Use update_heartbeat_config() to change heartbeat settings.
"""

import json
import logging
import re
from pathlib import Path

from langchain_core.tools import tool

log = logging.getLogger(__name__)

WORKSPACE = Path(__file__).parent.parent / "workspace"
HEARTBEAT_MD = WORKSPACE / "core" / "HEARTBEAT.md"
SCHEDULE_MD = WORKSPACE / "cron" / "schedule.md"

MIN_HEARTBEAT_MINUTES = 20
HEARTBEAT_ID = "heartbeat"


# ── md sync helpers ────────────────────────────────────────────────────────────

def _sync_schedule_md(service) -> None:
    """Rewrite workspace/cron/schedule.md from all non-heartbeat jobs in the registry."""
    lines = [
        "# Cron Schedule\n",
        "\n",
        "Machine-readable schedule parsed by the scheduler service.\n",
        "Each entry is a YAML-like block. Do not change the key names.\n",
    ]
    for job in service._jobs.values():
        if job["id"] == HEARTBEAT_ID:
            continue
        tc = job.get("trigger_config", {})
        if isinstance(tc, str):
            tc = json.loads(tc)
        cron_expr = tc.get("cron", "")
        tz = tc.get("tz", "UTC")
        prompt = job.get("prompt", "")
        lines.append(f"\n- id: {job['id']}\n")
        lines.append(f'  cron: "{cron_expr}"\n')
        lines.append(f"  tz: {tz}\n")
        lines.append(f'  prompt: "{prompt}"\n')

    SCHEDULE_MD.parent.mkdir(parents=True, exist_ok=True)
    SCHEDULE_MD.write_text("".join(lines), encoding="utf-8")
    log.info("[cron_tools] schedule.md synced (%d cron jobs).", sum(1 for j in service._jobs.values() if j["id"] != HEARTBEAT_ID))


def _sync_heartbeat_md(service) -> None:
    """Rewrite the Interval and Active hours lines in workspace/core/HEARTBEAT.md."""
    job = service._jobs.get(HEARTBEAT_ID)
    if not job:
        return

    tc = job.get("trigger_config", {})
    if isinstance(tc, str):
        tc = json.loads(tc)

    interval_minutes = int(tc.get("interval_minutes", 30))
    start_hour = int(tc.get("start_hour", 8))
    end_hour = int(tc.get("end_hour", 22))
    prompt = job.get("prompt", "")

    if not HEARTBEAT_MD.exists():
        HEARTBEAT_MD.parent.mkdir(parents=True, exist_ok=True)
        HEARTBEAT_MD.write_text(
            f"# Heartbeat Checklist\n\n"
            f"Interval: every {interval_minutes} minutes\n"
            f"Active hours: {start_hour:02d}:00\u2013{end_hour:02d}:00 (local time)\n\n"
            f"{prompt}\n",
            encoding="utf-8",
        )
        return

    text = HEARTBEAT_MD.read_text(encoding="utf-8")

    # Update Interval line
    text = re.sub(
        r"(?im)^Interval:.*$",
        f"Interval: every {interval_minutes} minutes",
        text,
    )
    # Update Active hours line
    text = re.sub(
        r"(?im)^Active hours?:.*$",
        f"Active hours: {start_hour:02d}:00\u2013{end_hour:02d}:00 (local time)",
        text,
    )

    HEARTBEAT_MD.write_text(text, encoding="utf-8")
    log.info("[cron_tools] HEARTBEAT.md synced (interval=%d min, active %02d:00\u2013%02d:00).",
             interval_minutes, start_hour, end_hour)


def _get_service():
    from services.scheduler_manager import get_service
    return get_service()


def _format_jobs(jobs: list[dict]) -> str:
    if not jobs:
        return "No scheduled jobs."
    lines = []
    for j in jobs:
        tc = j.get("trigger_config", {})
        if isinstance(tc, str):
            try:
                tc = json.loads(tc)
            except Exception:
                tc = {}
        job_type = j.get("type", "cron")
        if job_type == "heartbeat":
            schedule = f"every {tc.get('interval_minutes', 30)} min  (active {tc.get('start_hour', 8):02d}:00\u2013{tc.get('end_hour', 22):02d}:00)"
        else:
            schedule = tc.get("cron", "?")
            if tc.get("tz"):
                schedule += f"  tz={tc['tz']}"
        enabled = "enabled" if j.get("enabled", 1) else "disabled"
        next_run = j.get("next_run_time") or "—"
        lines.append(
            f"• [{enabled}] {j['id']}  |  {schedule}\n"
            f"  next: {next_run}\n"
            f"  prompt: {str(j.get('prompt',''))[:120]}{'...' if len(str(j.get('prompt',''))) > 120 else ''}"
        )
    return "\n\n".join(lines)


# ── Agent tools ────────────────────────────────────────────────────────────────

@tool
def list_cron_jobs() -> str:
    """List all scheduled cron jobs and the heartbeat, including their schedule, status, and next run time."""
    try:
        import asyncio
        service = _get_service()
        jobs = asyncio.run(service.list_jobs())
        return _format_jobs(jobs)
    except Exception as exc:
        return f"Error listing jobs: {exc}"


@tool
def add_cron_job(job_id: str, cron_expr: str, tz: str, prompt: str) -> str:
    """Add a new cron job to the scheduler.

    Args:
        job_id: Unique identifier for the job (cannot be 'heartbeat').
        cron_expr: Standard 5-part cron expression, e.g. "0 7 * * *" for 7 AM daily.
        tz: Timezone string, e.g. "UTC" or "Asia/Kuala_Lumpur".
        prompt: The instruction prompt the agent will receive when this job fires.
    """
    if job_id == HEARTBEAT_ID:
        return "Error: 'heartbeat' is a reserved job id. Use update_heartbeat_config() to modify it."
    try:
        import asyncio
        service = _get_service()
        if job_id in service._jobs:
            return f"Error: A job with id '{job_id}' already exists. Use update_cron_job() to modify it."
        parts = cron_expr.strip().split()
        if len(parts) != 5:
            return f"Error: cron_expr must have exactly 5 parts (got {len(parts)}). Example: '0 7 * * *'."
        job_def = {
            "id": job_id,
            "name": job_id,
            "type": "cron",
            "trigger_config": {"cron": cron_expr, "tz": tz},
            "prompt": prompt,
            "enabled": 1,
        }
        asyncio.run(service.add_job(job_def))
        _sync_schedule_md(service)
        return f"Cron job '{job_id}' created (schedule: {cron_expr} {tz}) and schedule.md updated."
    except Exception as exc:
        return f"Error adding job: {exc}"


@tool
def update_cron_job(job_id: str, cron_expr: str = None, tz: str = None,
                    prompt: str = None, enabled: bool = None) -> str:
    """Update an existing cron job's schedule, prompt, or enabled state.

    Args:
        job_id: ID of the job to update (cannot be 'heartbeat' — use update_heartbeat_config() for that).
        cron_expr: New cron expression (optional).
        tz: New timezone string (optional).
        prompt: New prompt text (optional).
        enabled: Set to True to enable or False to disable the job (optional).
    """
    if job_id == HEARTBEAT_ID:
        return "Error: use update_heartbeat_config() to modify the heartbeat job."
    try:
        import asyncio
        service = _get_service()
        if job_id not in service._jobs:
            return f"Error: Job '{job_id}' not found. Use list_cron_jobs() to see available jobs."

        patch: dict = {}
        existing = service._jobs[job_id]
        tc = existing.get("trigger_config", {})
        if isinstance(tc, str):
            tc = json.loads(tc)

        if cron_expr is not None or tz is not None:
            tc = dict(tc)
            if cron_expr is not None:
                parts = cron_expr.strip().split()
                if len(parts) != 5:
                    return f"Error: cron_expr must have exactly 5 parts (got {len(parts)})."
                tc["cron"] = cron_expr
            if tz is not None:
                tc["tz"] = tz
            patch["trigger_config"] = tc

        if prompt is not None:
            patch["prompt"] = prompt
        if enabled is not None:
            patch["enabled"] = 1 if enabled else 0

        if not patch:
            return "Nothing to update — provide at least one of: cron_expr, tz, prompt, enabled."

        asyncio.run(service.update_job(job_id, patch))
        _sync_schedule_md(service)
        return f"Cron job '{job_id}' updated and schedule.md synced."
    except Exception as exc:
        return f"Error updating job: {exc}"


@tool
def delete_cron_job(job_id: str) -> str:
    """Delete a cron job from the scheduler. The heartbeat job cannot be deleted.

    Args:
        job_id: ID of the job to delete.
    """
    if job_id == HEARTBEAT_ID:
        return "Error: the heartbeat cannot be deleted. It is a protected system job."
    try:
        import asyncio
        service = _get_service()
        if job_id not in service._jobs:
            return f"Error: Job '{job_id}' not found. Use list_cron_jobs() to see available jobs."
        asyncio.run(service.remove_job(job_id))
        _sync_schedule_md(service)
        return f"Cron job '{job_id}' deleted and schedule.md updated."
    except Exception as exc:
        return f"Error deleting job: {exc}"


@tool
def update_heartbeat_config(interval_minutes: int = None, active_start_hour: int = None,
                             active_end_hour: int = None, prompt: str = None) -> str:
    """Update the heartbeat configuration. All parameters are optional — only supplied fields are changed.

    Args:
        interval_minutes: How often the heartbeat fires (minimum 20 minutes).
        active_start_hour: Hour of day to start the heartbeat window (0–23), e.g. 8 for 8 AM.
        active_end_hour: Hour of day to end the heartbeat window (0–23), e.g. 22 for 10 PM.
        prompt: The instruction prompt executed on each heartbeat tick.
    """
    if interval_minutes is not None and interval_minutes < MIN_HEARTBEAT_MINUTES:
        return f"Error: heartbeat interval cannot be less than {MIN_HEARTBEAT_MINUTES} minutes."
    if active_start_hour is not None and not (0 <= active_start_hour <= 23):
        return "Error: active_start_hour must be between 0 and 23."
    if active_end_hour is not None and not (0 <= active_end_hour <= 23):
        return "Error: active_end_hour must be between 0 and 23."

    try:
        import asyncio
        service = _get_service()
        job = service._jobs.get(HEARTBEAT_ID)
        if not job:
            return "Error: heartbeat job not found in scheduler."

        tc = job.get("trigger_config", {})
        if isinstance(tc, str):
            tc = json.loads(tc)
        tc = dict(tc)

        patch: dict = {}
        changed: list[str] = []

        if interval_minutes is not None:
            tc["interval_minutes"] = interval_minutes
            changed.append(f"interval={interval_minutes} min")
        if active_start_hour is not None:
            tc["start_hour"] = active_start_hour
            changed.append(f"start_hour={active_start_hour:02d}:00")
        if active_end_hour is not None:
            tc["end_hour"] = active_end_hour
            changed.append(f"end_hour={active_end_hour:02d}:00")

        patch["trigger_config"] = tc

        if prompt is not None:
            patch["prompt"] = prompt
            changed.append("prompt updated")

        if not changed:
            return "Nothing to update — provide at least one of: interval_minutes, active_start_hour, active_end_hour, prompt."

        asyncio.run(service.update_job(HEARTBEAT_ID, patch))
        _sync_heartbeat_md(service)
        return f"Heartbeat updated ({', '.join(changed)}) and HEARTBEAT.md synced."
    except Exception as exc:
        return f"Error updating heartbeat: {exc}"
