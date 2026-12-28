"""Scheduler control plane with optional local SQLite persistence.

The API enables persistence. Standalone instances default to memory.
Exposes a clean async API consumed by the /scheduler/* REST endpoints.
"""

import asyncio
import json
import logging
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

WORKSPACE = Path(__file__).parent.parent / "workspace"
HEARTBEAT_CONFIG_PATH = WORKSPACE / "core" / "HEARTBEAT.md"
CRON_SCHEDULE_PATH = WORKSPACE / "cron" / "schedule.md"

HEARTBEAT_PROMPT = (
    "SYSTEM HEARTBEAT TRIGGER. Read core/HEARTBEAT.md and execute the checklist. "
    "If nothing needs attention, respond with exactly: HEARTBEAT_OK. "
    "If something needs attention, compose a brief message for User. "
    "Update state/current_state.json with last_heartbeat timestamp and result."
)

UTC = timezone.utc


# ── Schedule file parsers ─────────────────────────────────────────────────────

def _parse_heartbeat_config_sync(
    backend: Any = None, sandbox_home: str | None = None
) -> dict:
    config = {"interval_minutes": 30, "start_hour": 8, "end_hour": 22}
    text: str | None = None

    if text is None:
        if HEARTBEAT_CONFIG_PATH.exists():
            text = HEARTBEAT_CONFIG_PATH.read_text(encoding="utf-8")

    if text is None:
        return config

    m = re.search(
        r"(?i)^interval:\s*every\s+(\d+)\s+(minute|hour)s?", text, re.MULTILINE
    )
    if m:
        n, unit = int(m.group(1)), m.group(2).lower()
        config["interval_minutes"] = n if unit == "minute" else n * 60

    m = re.search(
        r"(?i)^active hours?:\s*(\d{1,2}):\d{2}\s*[–\-]\s*(\d{1,2}):\d{2}",
        text,
        re.MULTILINE,
    )
    if m:
        config["start_hour"] = int(m.group(1))
        config["end_hour"] = int(m.group(2))

    return config


def _parse_schedule_md(path: Path) -> list[dict]:
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8")
    entries = []
    blocks = re.split(r"(?m)^- id:", text)
    for block in blocks:
        block = block.strip()
        if not block:
            continue
        entry: dict = {}
        id_m = re.match(r"^(\S+)", block)
        if id_m:
            entry["id"] = id_m.group(1)
        cron_m = re.search(r'cron:\s*"([^"]+)"', block)
        if cron_m:
            entry["cron"] = cron_m.group(1)
        tz_m = re.search(r"tz:\s*(\S+)", block)
        if tz_m:
            entry["tz"] = tz_m.group(1)
        prompt_m = re.search(r'prompt:\s*"([^"]+)"', block, re.DOTALL)
        if prompt_m:
            entry["prompt"] = prompt_m.group(1)
        if all(k in entry for k in ("id", "cron", "prompt")):
            entries.append(entry)
    return entries


# ── Trigger factory ───────────────────────────────────────────────────────────

def _build_trigger(job_def: dict):
    """Build an APScheduler trigger from a job definition dict."""
    from apscheduler.triggers.cron import CronTrigger
    from apscheduler.triggers.date import DateTrigger
    from apscheduler.triggers.interval import IntervalTrigger

    job_type = job_def.get("type", "cron")
    cfg = job_def.get("trigger_config", {})
    if isinstance(cfg, str):
        cfg = json.loads(cfg)

    if job_type == "cron":
        cron_expr = cfg.get("cron", "0 7 * * *")
        tz = cfg.get("tz", "UTC")
        parts = cron_expr.split()
        if len(parts) != 5:
            raise ValueError(f"Invalid cron expression: {cron_expr}")
        minute, hour, day, month, dow = parts
        return CronTrigger(
            minute=minute,
            hour=hour,
            day=day,
            month=month,
            day_of_week=dow,
            timezone=tz,
        )

    if job_type in ("interval", "heartbeat"):
        minutes = int(cfg.get("interval_minutes", 30))
        return IntervalTrigger(minutes=minutes, start_date=datetime.now(UTC))

    if job_type == "oneshot":
        run_at = cfg.get("run_at")
        if not run_at:
            raise ValueError("oneshot job requires 'run_at' in trigger_config")
        return DateTrigger(run_date=run_at)

    raise ValueError(f"Unknown job type: {job_type}")


# ── SchedulerService ──────────────────────────────────────────────────────────

class SchedulerService:
    def __init__(self, agent: Any, backend: Any = None, sandbox_home: str | None = None,
                 *, database: Path | None = None):
        self._agent = agent
        self._backend = backend
        self._sandbox_home = sandbox_home
        self._scheduler = None
        self._last_heartbeat: str | None = None
        self._database = database
        self._db: sqlite3.Connection | None = None
        self._jobs: dict[str, dict] = {}
        self._runs: list[dict] = []
        self._run_counter: int = 0
        # Semaphores created in start() after event loop exists
        self._heartbeat_sem: asyncio.Semaphore | None = None
        self._cron_sem: asyncio.Semaphore | None = None

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    async def start(self) -> None:
        from apscheduler.schedulers.asyncio import AsyncIOScheduler

        if self._database:
            self._restore()
        await self._seed_heartbeat()
        await self._sync_schedule_md_from_sandbox()
        self._import_schedule_md()
        self._save_jobs()

        self._heartbeat_sem = asyncio.Semaphore(1)
        self._cron_sem = asyncio.Semaphore(3)

        self._scheduler = AsyncIOScheduler()
        self._scheduler.start()

        for job in self._jobs.values():
            if job.get("enabled", 1):
                try:
                    self._register_job(job)
                except Exception as exc:
                    log.error("[scheduler_service] Failed to register job %s: %s", job["id"], exc)

        log.info("[scheduler_service] Started with %d job(s).", sum(1 for j in self._jobs.values() if j.get("enabled", 1)))

    async def stop(self) -> None:
        if self._scheduler and self._scheduler.running:
            self._scheduler.shutdown(wait=False)
            log.info("[scheduler_service] Stopped.")
        if self._db:
            self._db.close()
            self._db = None

    # ── Public API ────────────────────────────────────────────────────────────

    async def add_job(self, job_def: dict) -> dict:
        now = datetime.now(UTC).isoformat()
        job_def.setdefault("id", uuid.uuid4().hex[:12])
        job_def.setdefault("name", job_def["id"])
        job_def.setdefault("enabled", 1)
        job_def["created_at"] = now
        job_def["updated_at"] = now

        tc = job_def.get("trigger_config", {})
        if isinstance(tc, dict):
            job_def["trigger_config"] = json.dumps(tc)

        self._jobs[job_def["id"]] = dict(job_def)
        self._save_jobs()

        if job_def.get("enabled", 1):
            try:
                self._register_job(job_def)
            except Exception as exc:
                log.error("[scheduler_service] Could not register new job %s: %s", job_def["id"], exc)

        await self._broadcast({"type": "scheduler_update", "event": "job_added", "job_id": job_def["id"]})
        return job_def

    async def remove_job(self, job_id: str) -> None:
        self._jobs.pop(job_id, None)
        self._save_jobs()
        self._unregister_job(job_id)
        await self._broadcast({"type": "scheduler_update", "event": "job_removed", "job_id": job_id})

    async def update_job(self, job_id: str, patch: dict) -> dict:
        existing = self._jobs.get(job_id)
        if not existing:
            raise KeyError(f"Job {job_id} not found")

        merged = dict(existing)
        merged.update(patch)
        merged["updated_at"] = datetime.now(UTC).isoformat()

        tc = merged.get("trigger_config", {})
        if isinstance(tc, dict):
            merged["trigger_config"] = json.dumps(tc)

        self._jobs[job_id] = merged
        self._save_jobs()

        self._unregister_job(job_id)
        if merged.get("enabled", 1):
            try:
                self._register_job(merged)
            except Exception as exc:
                log.error("[scheduler_service] Re-register failed for %s: %s", job_id, exc)

        await self._broadcast({"type": "scheduler_update", "event": "job_updated", "job_id": job_id})
        return merged

    async def enable_job(self, job_id: str) -> dict:
        return await self.update_job(job_id, {"enabled": 1})

    async def disable_job(self, job_id: str) -> dict:
        return await self.update_job(job_id, {"enabled": 0})

    async def run_now(self, job_id: str) -> None:
        job = self._jobs.get(job_id)
        if not job:
            raise KeyError(f"Job {job_id} not found")
        asyncio.create_task(self._execute_job(job["id"], job["prompt"], job["type"], manual=True))

    async def list_jobs(self) -> list[dict]:
        jobs = [dict(j) for j in self._jobs.values()]
        for job in jobs:
            job["next_run_time"] = self._get_next_run(job["id"])
        return sorted(jobs, key=lambda j: j.get("created_at", ""))

    async def get_job(self, job_id: str) -> dict | None:
        job = self._jobs.get(job_id)
        if job:
            job = dict(job)
            job["next_run_time"] = self._get_next_run(job_id)
        return job

    async def get_run_history(self, job_id: str, limit: int = 20) -> list[dict]:
        runs = [r for r in self._runs if r["job_id"] == job_id]
        runs.sort(key=lambda r: r["started_at"], reverse=True)
        return runs[:limit]

    async def reload_from_file(self) -> dict:
        await self._sync_schedule_md_from_sandbox()
        imported, skipped = self._import_schedule_md()
        self._save_jobs()
        registered_ids = {j.id for j in (self._scheduler.get_jobs() if self._scheduler else [])}
        for job in self._jobs.values():
            aps_id = self._apscheduler_job_id(job["id"])
            if job.get("enabled", 1) and aps_id not in registered_ids:
                try:
                    self._register_job(job)
                except Exception as exc:
                    log.error("[scheduler_service] Reload register failed %s: %s", job["id"], exc)
        await self._broadcast({"type": "scheduler_update", "event": "reloaded"})
        return {"imported": imported, "skipped": skipped}

    async def _sync_schedule_md_from_sandbox(self) -> None:
        if self._backend is None or self._sandbox_home is None:
            log.debug("[scheduler_service] Sandbox sync skipped — no backend/sandbox_home.")
            return

        candidates = [
            f"{self._sandbox_home}/workspace/cron/schedule.md",
            f"{self._sandbox_home}/cron/schedule.md",
        ]

        for remote_path in candidates:
            try:
                log.info("[scheduler_service] Trying sandbox path: %s", remote_path)
                results = await asyncio.to_thread(self._backend.download_files, [remote_path])
                if results and results[0].content is not None:
                    raw = results[0].content
                    text = raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
                    if text.strip():
                        CRON_SCHEDULE_PATH.parent.mkdir(parents=True, exist_ok=True)
                        CRON_SCHEDULE_PATH.write_text(text, encoding="utf-8")
                        log.info(
                            "[scheduler_service] Synced schedule.md from %s (%d bytes).",
                            remote_path, len(text),
                        )
                        return
                    log.debug("[scheduler_service] %s was empty, trying next.", remote_path)
            except Exception as exc:
                log.warning("[scheduler_service] Could not fetch %s: %s", remote_path, exc)

        log.error("[scheduler_service] schedule.md not found in sandbox — tried: %s", candidates)

    async def get_status(self) -> dict:
        enabled_count = sum(1 for j in self._jobs.values() if j.get("enabled", 1))
        return {
            "running": self._scheduler is not None and self._scheduler.running,
            "job_count": len(self._jobs),
            "enabled_count": enabled_count,
            "last_heartbeat": self._last_heartbeat,
            "next_heartbeat": self._get_next_run("heartbeat"),
        }

    # ── Registration helpers ──────────────────────────────────────────────────

    def _apscheduler_job_id(self, job_id: str) -> str:
        return f"svc:{job_id}"

    def _register_job(self, job: dict) -> None:
        if self._scheduler is None:
            return
        trigger = _build_trigger(job)
        aps_id = self._apscheduler_job_id(job["id"])
        self._scheduler.add_job(
            self._execute_job,
            trigger,
            args=[job["id"], job["prompt"], job["type"]],
            id=aps_id,
            name=job.get("name", job["id"]),
            replace_existing=True,
            misfire_grace_time=300,
            coalesce=True,
        )

    def _unregister_job(self, job_id: str) -> None:
        if self._scheduler is None:
            return
        aps_id = self._apscheduler_job_id(job_id)
        try:
            self._scheduler.remove_job(aps_id)
        except Exception:
            pass

    def _get_next_run(self, job_id: str) -> str | None:
        if self._scheduler is None:
            return None
        aps_id = self._apscheduler_job_id(job_id)
        job = self._scheduler.get_job(aps_id)
        if job and job.next_run_time:
            return job.next_run_time.isoformat()
        return None

    # ── Job execution ─────────────────────────────────────────────────────────

    async def _execute_job(self, job_id: str, prompt: str, job_type: str, manual: bool = False) -> None:
        sem = self._heartbeat_sem if job_type == "heartbeat" else self._cron_sem

        if job_type == "heartbeat":
            if sem.locked():
                log.info("[scheduler_service] Heartbeat skipped — already running.")
                return
            await sem.acquire()
        else:
            await sem.acquire()

        if job_type == "oneshot" and not manual and job_id in self._jobs:
            self._jobs[job_id]["enabled"] = 0
        run_id = self._record_run_start(job_id)
        await self._broadcast({"type": "scheduler_update", "event": "job_started", "job_id": job_id})
        thread_id = f"{job_type}:{job_id}:{uuid.uuid4().hex[:8]}"

        try:
            if job_type == "heartbeat" and not manual:
                job = self._jobs.get(job_id)
                if job:
                    tc = job.get("trigger_config", {})
                    if isinstance(tc, str):
                        tc = json.loads(tc)
                    start_h = int(tc.get("start_hour", 8))
                    end_h = int(tc.get("end_hour", 22))
                    if not (start_h <= datetime.now().hour < end_h):
                        log.debug("[scheduler_service] Heartbeat skipped — outside active hours.")
                        self._record_run_finish(run_id, "skipped", None, "Outside active hours")
                        return

            output = await self._invoke_agent(prompt, thread_id, job_id)
            self._record_run_finish(run_id, "ok", None, output)

            if job_type == "heartbeat":
                self._last_heartbeat = datetime.now(UTC).isoformat()

        except Exception as exc:
            err = str(exc)
            log.error("[scheduler_service] Job %s failed: %s", job_id, err)
            self._record_run_finish(run_id, "error", err, None)
            await self._broadcast({
                "type": "notification",
                "source": f"scheduler:{job_id}",
                "message": f"Scheduled job '{job_id}' failed: {err}",
            })
        finally:
            sem.release()
            await self._broadcast({"type": "scheduler_update", "event": "job_finished", "job_id": job_id})

    async def _invoke_agent(self, prompt: str, thread_id: str, source: str) -> str | None:
        if self._agent is None:
            log.warning("[scheduler_service] No agent — skipping invocation.")
            return None

        config = {"configurable": {"thread_id": thread_id}, "recursion_limit": 10000}
        _TRANSIENT = ("500", "503", "INTERNAL", "UNAVAILABLE", "rate limit", "quota")
        _BACKOFFS = [5, 15]  # seconds between retries

        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                result = await self._agent.ainvoke(
                    {"messages": [{"role": "user", "content": prompt}]},
                    config,
                )
                break  # success
            except Exception as exc:
                err_str = str(exc)
                if not any(t in err_str for t in _TRANSIENT):
                    raise  # non-transient error — fail immediately
                last_exc = exc
                if attempt < len(_BACKOFFS):
                    wait = _BACKOFFS[attempt]
                    log.warning(
                        "[scheduler_service] Job %s attempt %d failed (transient), retrying in %ds: %s",
                        source, attempt + 1, wait, err_str,
                    )
                    await asyncio.sleep(wait)
        else:
            raise last_exc  # all 3 attempts exhausted
        messages = result.get("messages", []) if isinstance(result, dict) else []
        last_ai = next(
            (m for m in reversed(messages) if getattr(m, "type", "") == "ai"), None
        )
        if not last_ai:
            return None

        content = last_ai.content if isinstance(last_ai.content, str) else ""
        if isinstance(last_ai.content, list):
            parts = [
                item.get("text", "")
                for item in last_ai.content
                if isinstance(item, dict) and item.get("type") == "text"
            ]
            content = "".join(parts)
        content = content.strip()

        if content and content != "HEARTBEAT_OK":
            await self._broadcast({
                "type": "scheduler_result",
                "source": source,
                "content": content,
            })

        return content

    # ── Single-process storage helpers ──────────────────────────────────────

    def _restore(self) -> None:
        db = self._db = sqlite3.connect(self._database)
        db.execute("CREATE TABLE IF NOT EXISTS schedule (id INTEGER PRIMARY KEY, jobs TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS runs (id INTEGER PRIMARY KEY, data TEXT)")
        row = db.execute("SELECT jobs FROM schedule WHERE id=1").fetchone()
        if row:
            self._jobs = json.loads(row[0])
        self._runs = [json.loads(r[0]) for r in db.execute("SELECT data FROM runs ORDER BY id")]
        for run in self._runs:
            self._run_counter = run["id"]
            if run["status"] == "running":
                # Never replay an interrupted local tool call with possible side effects.
                self._record_run_finish(run["id"], "error", "Interrupted by restart", None)
            elif run["job_id"] == "heartbeat" and run["status"] == "ok":
                self._last_heartbeat = run["finished_at"]

    def _save_jobs(self) -> None:
        if self._db:
            with self._db:
                self._db.execute("INSERT OR REPLACE INTO schedule VALUES (1, ?)",
                                 (json.dumps(self._jobs),))

    def _save_run(self, run: dict) -> None:
        if self._db:
            with self._db:
                self._db.execute("INSERT OR REPLACE INTO runs VALUES (?, ?)",
                                 (run["id"], json.dumps(run)))
                if run["status"] == "running":
                    # Persist one-shot consumption and its start together.
                    self._db.execute("INSERT OR REPLACE INTO schedule VALUES (1, ?)",
                                     (json.dumps(self._jobs),))

    def _record_run_start(self, job_id: str) -> int:
        self._run_counter += 1
        run = {
            "id": self._run_counter,
            "job_id": job_id,
            "thread_id": None,
            "started_at": datetime.now(UTC).isoformat(),
            "finished_at": None,
            "status": "running",
            "error": None,
            "output": None,
        }
        self._runs.append(run)
        self._save_run(run)
        return self._run_counter

    def _record_run_finish(
        self, run_id: int, status: str, error: str | None, output: str | None
    ) -> None:
        for run in self._runs:
            if run["id"] == run_id:
                run["finished_at"] = datetime.now(UTC).isoformat()
                run["status"] = status
                run["error"] = error
                run["output"] = output
                self._save_run(run)
                break

    def _import_schedule_md(self) -> tuple[int, int]:
        entries = _parse_schedule_md(CRON_SCHEDULE_PATH)
        imported = skipped = 0
        for entry in entries:
            if entry["id"] in self._jobs:
                skipped += 1
                continue
            now = datetime.now(UTC).isoformat()
            tc = json.dumps({"cron": entry["cron"], "tz": entry.get("tz", "UTC")})
            self._jobs[entry["id"]] = {
                "id": entry["id"],
                "name": entry["id"],
                "type": "cron",
                "trigger_config": tc,
                "prompt": entry["prompt"],
                "enabled": 1,
                "created_at": now,
                "updated_at": now,
            }
            imported += 1
        return imported, skipped

    async def _seed_heartbeat(self) -> None:
        if "heartbeat" in self._jobs:
            return

        hb_cfg = await asyncio.to_thread(
            _parse_heartbeat_config_sync, self._backend, self._sandbox_home
        )
        now = datetime.now(UTC).isoformat()
        tc = json.dumps({
            "interval_minutes": hb_cfg["interval_minutes"],
            "start_hour": hb_cfg["start_hour"],
            "end_hour": hb_cfg["end_hour"],
        })
        self._jobs["heartbeat"] = {
            "id": "heartbeat",
            "name": "Heartbeat",
            "type": "heartbeat",
            "trigger_config": tc,
            "prompt": HEARTBEAT_PROMPT,
            "enabled": 1,
            "created_at": now,
            "updated_at": now,
        }
        log.info(
            "[scheduler_service] Heartbeat seeded (every %d min, active %02d:00–%02d:00).",
            hb_cfg["interval_minutes"],
            hb_cfg["start_hour"],
            hb_cfg["end_hour"],
        )

    async def _broadcast(self, msg: dict) -> None:
        try:
            from services.notifications import broadcast
            await broadcast(msg)
        except Exception as exc:
            log.debug("[scheduler_service] Broadcast failed: %s", exc)
