"""Autonomous scheduler for .

Responsibilities:
- Heartbeat on an interval read from workspace/core/HEARTBEAT.md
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
_backend: Any | None = None          # sandbox/filesystem backend (set in start_scheduler)
_sandbox_home: str | None = None     # absolute sandbox path, or None in local mode

WORKSPACE = Path(__file__).parent / "workspace"
CRON_SCHEDULE_PATH = WORKSPACE / "cron" / "schedule.md"
HEARTBEAT_CONFIG_PATH = WORKSPACE / "core" / "HEARTBEAT.md"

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


# ── Heartbeat config parser ────────────────────────────────────────────────────

async def _parse_heartbeat_config() -> dict:
    """Read interval and active hours from HEARTBEAT.md.

    In sandbox mode, downloads the file from the sandbox so the agent's live edits
    are always reflected. Falls back to local disk in non-sandbox mode.

    Recognised lines (case-insensitive):
        Interval: every N minutes
        Interval: every N hours
        Active hours: HH:MM–HH:MM  (en-dash or hyphen)

    Returns a dict with keys:
        interval_minutes (int, default 30)
        start_hour       (int, default 8)
        end_hour         (int, default 22)
    """
    config = {"interval_minutes": 30, "start_hour": 8, "end_hour": 22}

    text: str | None = None

    # ── Sandbox: download live copy ──
    if _backend is not None and _sandbox_home is not None:
        remote_path = f"{_sandbox_home}/core/HEARTBEAT.md"
        try:
            results = await asyncio.to_thread(_backend.download_files, [remote_path])
            if results and results[0].content is not None:
                raw = results[0].content
                text = raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
        except Exception as exc:
            log.warning("[scheduler] Could not fetch HEARTBEAT.md from sandbox: %s", exc)

    # ── Local fallback ──
    if text is None:
        if not HEARTBEAT_CONFIG_PATH.exists():
            return config
        text = HEARTBEAT_CONFIG_PATH.read_text(encoding="utf-8")

    # Interval: every N minutes / every N hours
    m = re.search(r"(?i)^interval:\s*every\s+(\d+)\s+(minute|hour)s?", text, re.MULTILINE)
    if m:
        n, unit = int(m.group(1)), m.group(2).lower()
        config["interval_minutes"] = n if unit == "minute" else n * 60

    # Active hours: HH:MM[–-]HH:MM
    m = re.search(r"(?i)^active hours?:\s*(\d{1,2}):\d{2}\s*[–\-]\s*(\d{1,2}):\d{2}", text, re.MULTILINE)
    if m:
        config["start_hour"] = int(m.group(1))
        config["end_hour"] = int(m.group(2))

    return config


def _interval_to_cron_minute(interval_minutes: int) -> str:
    """Convert an interval (in minutes) to an APScheduler CronTrigger minute expression.

    Examples:
        15  →  "0,15,30,45"
        20  →  "0,20,40"
        30  →  "0,30"
        60  →  "0"
        90+ →  "0"  (fire at the top of every hour; use interval trigger for >60 min)
    """
    if interval_minutes <= 0 or interval_minutes >= 60:
        return "0"
    offsets = list(range(0, 60, interval_minutes))
    return ",".join(str(o) for o in offsets)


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
    """Execute a heartbeat cycle, respecting active hours from HEARTBEAT.md."""
    cfg = await _parse_heartbeat_config()
    now = datetime.now()
    hour = now.hour  # local server time

    if not (cfg["start_hour"] <= hour < cfg["end_hour"]):
        log.debug(
            "[scheduler] Heartbeat skipped — outside active hours (%02d:00–%02d:00, current %d:xx).",
            cfg["start_hour"], cfg["end_hour"], hour,
        )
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

async def start_scheduler(agent: Any, backend: Any = None, sandbox_home: str | None = None) -> None:
    """Initialize APScheduler and register heartbeat + cron jobs."""
    global _scheduler, _agent_invoker, _backend, _sandbox_home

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
    _backend = backend
    _sandbox_home = sandbox_home
    _scheduler = AsyncIOScheduler()

    # ── Heartbeat: interval + active hours read from HEARTBEAT.md ──
    hb_cfg = await _parse_heartbeat_config()
    interval_min = hb_cfg["interval_minutes"]
    start_h = hb_cfg["start_hour"]
    end_h = hb_cfg["end_hour"]

    if interval_min >= 60:
        # Use IntervalTrigger for intervals ≥ 1 hour
        from apscheduler.triggers.interval import IntervalTrigger as _IT
        hb_trigger = _IT(minutes=interval_min)
    else:
        minute_expr = _interval_to_cron_minute(interval_min)
        hb_trigger = CronTrigger(minute=minute_expr)

    _scheduler.add_job(
        run_heartbeat,
        hb_trigger,
        id="heartbeat",
        name="Heartbeat",
        replace_existing=True,
    )
    log.info(
        "[scheduler] Heartbeat registered (every %d min, active %02d:00–%02d:00).",
        interval_min, start_h, end_h,
    )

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
