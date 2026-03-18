"""Autonomous scheduler for .

Responsibilities:
- Heartbeat every 30 minutes (08:00–22:00 MYT)
- Cron jobs parsed from workspace/cron/schedule.md
- Each invocation uses an isolated thread_id to avoid polluting User's chat
"""

import asyncio
import logging
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Callable, Any

log = logging.getLogger(__name__)

_scheduler = None
_agent_invoker: Callable | None = None

WORKSPACE = Path(__file__).parent / "workspace"
CRON_SCHEDULE_PATH = WORKSPACE / "cron" / "schedule.md"

HEARTBEAT_PROMPT = (
    "SYSTEM HEARTBEAT TRIGGER. Read core/HEARTBEAT.md and execute the checklist. "
    "If nothing needs attention, respond with exactly: HEARTBEAT_OK. "
    "If something needs attention, compose a brief message for User. "
    "Update state/current_state.json with last_heartbeat timestamp and result."
)


# ── Schedule parser ────────────────────────────────────────────────────────────

def _parse_schedule(path: Path) -> list[dict]:
    """Parse YAML-like cron entries from schedule.md.

    Expected format per entry (separated by blank lines or dashes):
        - id: some_id
          cron: "0 7 * * *"
          tz: Asia/Kuala_Lumpur
          prompt: "..."
    """
    if not path.exists():
        return []

    text = path.read_text(encoding="utf-8")
    entries = []

    # Split on lines starting with "- id:"
    blocks = re.split(r'(?m)^- id:', text)
    for block in blocks:
        block = block.strip()
        if not block:
            continue
        entry: dict = {}

        id_m = re.match(r'^(\S+)', block)
        if id_m:
            entry["id"] = id_m.group(1)

        cron_m = re.search(r'cron:\s*"([^"]+)"', block)
        if cron_m:
            entry["cron"] = cron_m.group(1)

        tz_m = re.search(r'tz:\s*(\S+)', block)
        if tz_m:
            entry["tz"] = tz_m.group(1)

        prompt_m = re.search(r'prompt:\s*"([^"]+)"', block, re.DOTALL)
        if prompt_m:
            entry["prompt"] = prompt_m.group(1)

        if all(k in entry for k in ("id", "cron", "prompt")):
            entries.append(entry)

    return entries


# ── Agent invocation helpers ───────────────────────────────────────────────────

async def _invoke_agent(prompt: str, thread_id: str, source: str = "system") -> None:
    """Call the agent with an isolated thread so it doesn't touch User's history.

    If the agent produces a non-empty, non-HEARTBEAT_OK response, it is broadcast
    to all connected frontend clients via the notifications SSE channel.
    """
    if _agent_invoker is None:
        log.warning("[scheduler] Agent invoker not set — skipping invocation.")
        return

    config = {"configurable": {"thread_id": thread_id}, "recursion_limit": 10000}
    try:
        result = await _agent_invoker.ainvoke(
            {"messages": [{"role": "user", "content": prompt}]},
            config,
        )
        log.info("[scheduler] Agent response for thread %s received.", thread_id)

        # Extract the last AI message and push to frontend if it contains user-facing content
        messages = result.get("messages", []) if isinstance(result, dict) else []
        last_ai = next(
            (m for m in reversed(messages) if getattr(m, "type", "") == "ai"),
            None,
        )
        if last_ai:
            content = last_ai.content if isinstance(last_ai.content, str) else ""
            if isinstance(last_ai.content, list):
                # Handle multi-part content blocks
                parts = [
                    item.get("text", "")
                    for item in last_ai.content
                    if isinstance(item, dict) and item.get("type") == "text"
                ]
                content = "".join(parts)
            content = content.strip()
            if content and content != "HEARTBEAT_OK":
                from notifications import broadcast
                await broadcast({"type": "notification", "source": source, "message": content})
                log.info("[scheduler] Notification broadcast for thread %s.", thread_id)

    except Exception as exc:
        log.error("[scheduler] Agent invocation failed for thread %s: %s", thread_id, exc)


async def run_heartbeat() -> None:
    """Execute a heartbeat cycle."""
    now = datetime.now()
    hour = now.hour  # local server time; adjust if needed

    # Only fire during active hours (08:00–22:00) — basic guard
    if not (8 <= hour < 22):
        log.debug("[scheduler] Heartbeat skipped — outside active hours (%d:xx).", hour)
        return

    log.info("[scheduler] Running heartbeat.")
    thread_id = f"heartbeat:{now.strftime('%Y%m%d-%H%M')}"
    await _invoke_agent(HEARTBEAT_PROMPT, thread_id, source="heartbeat")


async def run_cron_job(job_id: str, prompt: str) -> None:
    """Execute a scheduled cron job."""
    log.info("[scheduler] Running cron job: %s", job_id)
    thread_id = f"cron:{job_id}:{uuid.uuid4().hex[:8]}"
    await _invoke_agent(prompt, thread_id, source=f"cron:{job_id}")


# ── Scheduler lifecycle ────────────────────────────────────────────────────────

async def start_scheduler(agent: Any) -> None:
    """Initialize APScheduler and register heartbeat + cron jobs."""
    global _scheduler, _agent_invoker

    try:
        from apscheduler.schedulers.asyncio import AsyncIOScheduler
        from apscheduler.triggers.cron import CronTrigger
    except ImportError:
        log.warning(
            "[scheduler] APScheduler not installed. Scheduler disabled. "
            "Run: uv add apscheduler"
        )
        return

    _agent_invoker = agent
    _scheduler = AsyncIOScheduler()

    # ── Heartbeat: every 30 minutes ──
    _scheduler.add_job(
        run_heartbeat,
        CronTrigger(minute="0,30"),
        id="heartbeat",
        name=" Heartbeat",
        replace_existing=True,
    )
    log.info("[scheduler] Heartbeat registered (every 30 min).")

    # ── Cron jobs from schedule.md ──
    await _load_cron_jobs()

    _scheduler.start()
    log.info("[scheduler] Scheduler started.")


async def _load_cron_jobs() -> None:
    """Parse schedule.md and register each job with APScheduler."""
    if _scheduler is None:
        return

    try:
        from apscheduler.triggers.cron import CronTrigger
    except ImportError:
        return

    entries = _parse_schedule(CRON_SCHEDULE_PATH)
    for entry in entries:
        job_id = entry["id"]
        cron_expr = entry["cron"]
        tz = entry.get("tz", "UTC")
        prompt = entry["prompt"]

        # Parse "m h dom mon dow" cron expression
        parts = cron_expr.split()
        if len(parts) != 5:
            log.warning("[scheduler] Invalid cron expression for job %s: %s", job_id, cron_expr)
            continue

        minute, hour, day, month, day_of_week = parts

        try:
            trigger = CronTrigger(
                minute=minute,
                hour=hour,
                day=day,
                month=month,
                day_of_week=day_of_week,
                timezone=tz,
            )
            _scheduler.add_job(
                run_cron_job,
                trigger,
                args=[job_id, prompt],
                id=f"cron:{job_id}",
                name=f"Cron: {job_id}",
                replace_existing=True,
            )
            log.info("[scheduler] Cron job registered: %s (%s, tz=%s)", job_id, cron_expr, tz)
        except Exception as exc:
            log.error("[scheduler] Failed to register cron job %s: %s", job_id, exc)

    if not entries:
        log.info("[scheduler] No cron jobs found in schedule.md.")


async def stop_scheduler() -> None:
    """Gracefully shut down the scheduler."""
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        log.info("[scheduler] Scheduler stopped.")
        _scheduler = None
