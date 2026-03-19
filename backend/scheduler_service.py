"""Persistent, runtime-manageable scheduler control plane.

Backs APScheduler with SQLite so jobs survive restarts. Exposes a clean
async API consumed by the /scheduler/* REST endpoints.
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

WORKSPACE = Path(__file__).parent / "workspace"
HEARTBEAT_CONFIG_PATH = WORKSPACE / "core" / "HEARTBEAT.md"
CRON_SCHEDULE_PATH = WORKSPACE / "cron" / "schedule.md"

HEARTBEAT_PROMPT = (
    "SYSTEM HEARTBEAT TRIGGER. Read core/HEARTBEAT.md and execute the checklist. "
    "If nothing needs attention, respond with exactly: HEARTBEAT_OK. "
    "If something needs attention, compose a brief message for User. "
    "Update state/current_state.json with last_heartbeat timestamp and result."
)

UTC = timezone.utc


# ── DB helpers ────────────────────────────────────────────────────────────────

def _open_db(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def _init_db_sync(db_path: str) -> None:
    conn = _open_db(db_path)
    try:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS scheduler_jobs (
                id TEXT PRIMARY KEY,
                name TEXT,
                type TEXT,
                trigger_config TEXT,
                prompt TEXT,
                enabled INTEGER DEFAULT 1,
                created_at TEXT,
                updated_at TEXT
            );
            CREATE TABLE IF NOT EXISTS scheduler_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id TEXT NOT NULL,
                thread_id TEXT,
                started_at TEXT NOT NULL,
                finished_at TEXT,
                status TEXT,
                error TEXT,
                output TEXT
            );
        """)
        conn.commit()
    finally:
        conn.close()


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

    if job_type == "interval":
        minutes = int(cfg.get("interval_minutes", 30))
        return IntervalTrigger(
            minutes=minutes,
            start_date=datetime.now(UTC),
        )

    if job_type == "heartbeat":
        interval_min = int(cfg.get("interval_minutes", 30))
        if interval_min >= 60:
            return IntervalTrigger(
                minutes=interval_min,
                start_date=datetime.now(UTC),
            )
        return IntervalTrigger(
            minutes=interval_min,
            start_date=datetime.now(UTC),
        )

    if job_type == "oneshot":
        run_at = cfg.get("run_at")
        if not run_at:
            raise ValueError("oneshot job requires 'run_at' in trigger_config")
        return DateTrigger(run_date=run_at)

    raise ValueError(f"Unknown job type: {job_type}")


# ── SchedulerService ──────────────────────────────────────────────────────────

class SchedulerService:
    def __init__(self, agent: Any, backend: Any = None, sandbox_home: str | None = None):
        self._agent = agent
        self._backend = backend
        self._sandbox_home = sandbox_home
        self._scheduler = None
        self._db_path: str = str(Path(__file__).parent / "checkpoints.db")
        self._last_heartbeat: str | None = None
        # Semaphores created in start() after event loop exists
        self._heartbeat_sem: asyncio.Semaphore | None = None
        self._cron_sem: asyncio.Semaphore | None = None

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    async def start(self) -> None:
        from apscheduler.schedulers.asyncio import AsyncIOScheduler

        await asyncio.to_thread(_init_db_sync, self._db_path)

        # Seed heartbeat from config file if no heartbeat row exists
        await self._seed_heartbeat()

        # Sync schedule.md from sandbox (no-op in local mode), then import new entries
        await self._sync_schedule_md_from_sandbox()
        await asyncio.to_thread(self._import_schedule_md_sync)

        # Create semaphores on the running event loop
        self._heartbeat_sem = asyncio.Semaphore(1)
        self._cron_sem = asyncio.Semaphore(3)

        self._scheduler = AsyncIOScheduler()
        self._scheduler.start()

        # Load all enabled jobs from DB and register with APScheduler
        jobs = await self._list_jobs_db()
        for job in jobs:
            if job["enabled"]:
                try:
                    self._register_job(job)
                except Exception as exc:
                    log.error("[scheduler_service] Failed to register job %s: %s", job["id"], exc)

        log.info("[scheduler_service] Started with %d job(s).", sum(1 for j in jobs if j["enabled"]))

    async def stop(self) -> None:
        if self._scheduler and self._scheduler.running:
            self._scheduler.shutdown(wait=False)
            log.info("[scheduler_service] Stopped.")

    # ── Public API ────────────────────────────────────────────────────────────

    async def add_job(self, job_def: dict) -> dict:
        """Persist to DB, register immediately, broadcast SSE."""
        now = datetime.now(UTC).isoformat()
        job_def.setdefault("id", uuid.uuid4().hex[:12])
        job_def.setdefault("name", job_def["id"])
        job_def.setdefault("enabled", 1)
        job_def["created_at"] = now
        job_def["updated_at"] = now

        # Normalise trigger_config to JSON string for storage
        tc = job_def.get("trigger_config", {})
        if isinstance(tc, dict):
            job_def["trigger_config"] = json.dumps(tc)

        await asyncio.to_thread(self._upsert_job_sync, job_def)

        if job_def.get("enabled", 1):
            try:
                self._register_job(job_def)
            except Exception as exc:
                log.error("[scheduler_service] Could not register new job %s: %s", job_def["id"], exc)

        await self._broadcast({"type": "scheduler_update", "event": "job_added", "job_id": job_def["id"]})
        return job_def

    async def remove_job(self, job_id: str) -> None:
        await asyncio.to_thread(self._delete_job_sync, job_id)
        self._unregister_job(job_id)
        await self._broadcast({"type": "scheduler_update", "event": "job_removed", "job_id": job_id})

    async def update_job(self, job_id: str, patch: dict) -> dict:
        existing = await self._get_job_db(job_id)
        if not existing:
            raise KeyError(f"Job {job_id} not found")

        # Merge patch
        merged = dict(existing)
        merged.update(patch)
        merged["updated_at"] = datetime.now(UTC).isoformat()

        tc = merged.get("trigger_config", {})
        if isinstance(tc, dict):
            merged["trigger_config"] = json.dumps(tc)

        await asyncio.to_thread(self._upsert_job_sync, merged)

        # Re-register trigger if anything changed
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
        """Fire the job immediately regardless of enabled state or active hours."""
        job = await self._get_job_db(job_id)
        if not job:
            raise KeyError(f"Job {job_id} not found")
        asyncio.create_task(self._execute_job(job["id"], job["prompt"], job["type"], manual=True))

    async def list_jobs(self) -> list[dict]:
        jobs = await self._list_jobs_db()
        for job in jobs:
            job["next_run_time"] = self._get_next_run(job["id"])
        return jobs

    async def get_job(self, job_id: str) -> dict | None:
        job = await self._get_job_db(job_id)
        if job:
            job["next_run_time"] = self._get_next_run(job_id)
        return job

    async def get_run_history(self, job_id: str, limit: int = 20) -> list[dict]:
        return await asyncio.to_thread(self._get_runs_sync, job_id, limit)

    async def reload_from_file(self) -> dict:
        # In sandbox mode, download the live schedule.md to local disk first
        await self._sync_schedule_md_from_sandbox()
        imported, skipped = await asyncio.to_thread(self._import_schedule_md_sync)
        # Re-register newly imported enabled jobs
        registered_ids = {j.id for j in (self._scheduler.get_jobs() if self._scheduler else [])}
        jobs = await self._list_jobs_db()
        for job in jobs:
            aps_id = self._apscheduler_job_id(job["id"])
            if job["enabled"] and aps_id not in registered_ids:
                try:
                    self._register_job(job)
                except Exception as exc:
                    log.error("[scheduler_service] Reload register failed %s: %s", job["id"], exc)
        await self._broadcast({"type": "scheduler_update", "event": "reloaded"})
        return {"imported": imported, "skipped": skipped}

    async def _sync_schedule_md_from_sandbox(self) -> None:
        """Download schedule.md from the sandbox to local disk so the parser can read it.

        Tries two candidate paths because SANDBOX_HOME may be the user home (/home/daytona)
        while the agent writes workspace files into the /workspace sub-directory.
        """
        if self._backend is None or self._sandbox_home is None:
            log.debug("[scheduler_service] Sandbox sync skipped — no backend/sandbox_home.")
            return

        # Agent files live under {SANDBOX_HOME}/workspace/ when sandbox CWD is the home dir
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
                        return  # success — stop trying
                    log.debug("[scheduler_service] %s was empty, trying next.", remote_path)
            except Exception as exc:
                log.warning("[scheduler_service] Could not fetch %s: %s", remote_path, exc)

        log.error("[scheduler_service] schedule.md not found in sandbox — tried: %s", candidates)

    async def get_status(self) -> dict:
        jobs = await self._list_jobs_db()
        enabled_count = sum(1 for j in jobs if j["enabled"])
        next_hb = self._get_next_run("heartbeat")
        return {
            "running": self._scheduler is not None and self._scheduler.running,
            "job_count": len(jobs),
            "enabled_count": enabled_count,
            "last_heartbeat": self._last_heartbeat,
            "next_heartbeat": next_hb,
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
            pass  # not registered → ignore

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

        # Non-blocking acquire for heartbeat (skip if already running)
        if job_type == "heartbeat":
            if not sem.locked():
                acquired = True
                await sem.acquire()
            else:
                log.info("[scheduler_service] Heartbeat skipped — already running.")
                return
        else:
            acquired = True
            await sem.acquire()

        run_id = await asyncio.to_thread(self._record_run_start_sync, job_id)
        await self._broadcast({"type": "scheduler_update", "event": "job_started", "job_id": job_id})
        thread_id = f"{job_type}:{job_id}:{uuid.uuid4().hex[:8]}"

        try:
            # Active-hours gate for heartbeat (bypassed for manual run_now triggers)
            if job_type == "heartbeat" and not manual:
                job = await self._get_job_db(job_id)
                if job:
                    tc = job.get("trigger_config", {})
                    if isinstance(tc, str):
                        tc = json.loads(tc)
                    start_h = int(tc.get("start_hour", 8))
                    end_h = int(tc.get("end_hour", 22))
                    now_h = datetime.now().hour
                    if not (start_h <= now_h < end_h):
                        log.debug("[scheduler_service] Heartbeat skipped — outside active hours.")
                        await asyncio.to_thread(
                            self._record_run_finish_sync, run_id, "skipped", None, "Outside active hours"
                        )
                        return

            output = await self._invoke_agent(prompt, thread_id, job_id)
            await asyncio.to_thread(self._record_run_finish_sync, run_id, "ok", None, output)

            if job_type == "heartbeat":
                self._last_heartbeat = datetime.now(UTC).isoformat()

        except Exception as exc:
            err = str(exc)
            log.error("[scheduler_service] Job %s failed: %s", job_id, err)
            await asyncio.to_thread(self._record_run_finish_sync, run_id, "error", err, None)
            await self._broadcast({
                "type": "notification",
                "source": f"scheduler:{job_id}",
                "message": f"Scheduled job '{job_id}' failed: {err}",
            })
        finally:
            if acquired:
                sem.release()
            await self._broadcast({"type": "scheduler_update", "event": "job_finished", "job_id": job_id})

    async def _invoke_agent(self, prompt: str, thread_id: str, source: str) -> str | None:
        if self._agent is None:
            log.warning("[scheduler_service] No agent — skipping invocation.")
            return None

        config = {"configurable": {"thread_id": thread_id}, "recursion_limit": 10000}
        result = await self._agent.ainvoke(
            {"messages": [{"role": "user", "content": prompt}]},
            config,
        )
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
            # scheduler_result → frontend injects as a proper chat message pair
            await self._broadcast({
                "type": "scheduler_result",
                "source": source,   # job_id — used as display label
                "content": content,
            })

        return content

    # ── DB sync helpers (run via to_thread) ───────────────────────────────────

    def _upsert_job_sync(self, job: dict) -> None:
        conn = _open_db(self._db_path)
        try:
            conn.execute(
                """
                INSERT INTO scheduler_jobs (id, name, type, trigger_config, prompt, enabled, created_at, updated_at)
                VALUES (:id, :name, :type, :trigger_config, :prompt, :enabled, :created_at, :updated_at)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name, type=excluded.type,
                    trigger_config=excluded.trigger_config, prompt=excluded.prompt,
                    enabled=excluded.enabled, updated_at=excluded.updated_at
                """,
                job,
            )
            conn.commit()
        finally:
            conn.close()

    def _delete_job_sync(self, job_id: str) -> None:
        conn = _open_db(self._db_path)
        try:
            conn.execute("DELETE FROM scheduler_jobs WHERE id = ?", (job_id,))
            conn.commit()
        finally:
            conn.close()

    def _get_runs_sync(self, job_id: str, limit: int) -> list[dict]:
        conn = _open_db(self._db_path)
        try:
            rows = conn.execute(
                "SELECT * FROM scheduler_runs WHERE job_id = ? ORDER BY started_at DESC LIMIT ?",
                (job_id, limit),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def _record_run_start_sync(self, job_id: str) -> int:
        conn = _open_db(self._db_path)
        try:
            cur = conn.execute(
                "INSERT INTO scheduler_runs (job_id, started_at, status) VALUES (?, ?, 'running')",
                (job_id, datetime.now(UTC).isoformat()),
            )
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()

    def _record_run_finish_sync(
        self, run_id: int, status: str, error: str | None, output: str | None
    ) -> None:
        conn = _open_db(self._db_path)
        try:
            conn.execute(
                "UPDATE scheduler_runs SET finished_at=?, status=?, error=?, output=? WHERE id=?",
                (datetime.now(UTC).isoformat(), status, error, output, run_id),
            )
            conn.commit()
        finally:
            conn.close()

    def _import_schedule_md_sync(self) -> tuple[int, int]:
        entries = _parse_schedule_md(CRON_SCHEDULE_PATH)
        imported = skipped = 0
        conn = _open_db(self._db_path)
        try:
            for entry in entries:
                existing = conn.execute(
                    "SELECT id FROM scheduler_jobs WHERE id = ?", (entry["id"],)
                ).fetchone()
                if existing:
                    skipped += 1
                    continue
                now = datetime.now(UTC).isoformat()
                tc = json.dumps({"cron": entry["cron"], "tz": entry.get("tz", "UTC")})
                conn.execute(
                    "INSERT INTO scheduler_jobs (id, name, type, trigger_config, prompt, enabled, created_at, updated_at) "
                    "VALUES (?, ?, 'cron', ?, ?, 1, ?, ?)",
                    (entry["id"], entry["id"], tc, entry["prompt"], now, now),
                )
                imported += 1
            conn.commit()
        finally:
            conn.close()
        return imported, skipped

    async def _seed_heartbeat(self) -> None:
        existing = await self._get_job_db("heartbeat")
        if existing:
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
        job = {
            "id": "heartbeat",
            "name": "Heartbeat",
            "type": "heartbeat",
            "trigger_config": tc,
            "prompt": HEARTBEAT_PROMPT,
            "enabled": 1,
            "created_at": now,
            "updated_at": now,
        }
        await asyncio.to_thread(self._upsert_job_sync, job)
        log.info(
            "[scheduler_service] Heartbeat seeded (every %d min, active %02d:00–%02d:00).",
            hb_cfg["interval_minutes"],
            hb_cfg["start_hour"],
            hb_cfg["end_hour"],
        )

    async def _list_jobs_db(self) -> list[dict]:
        def _sync():
            conn = _open_db(self._db_path)
            try:
                rows = conn.execute("SELECT * FROM scheduler_jobs ORDER BY created_at").fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()
        return await asyncio.to_thread(_sync)

    async def _get_job_db(self, job_id: str) -> dict | None:
        def _sync():
            conn = _open_db(self._db_path)
            try:
                row = conn.execute(
                    "SELECT * FROM scheduler_jobs WHERE id = ?", (job_id,)
                ).fetchone()
                return dict(row) if row else None
            finally:
                conn.close()
        return await asyncio.to_thread(_sync)

    async def _broadcast(self, msg: dict) -> None:
        try:
            from notifications import broadcast
            await broadcast(msg)
        except Exception as exc:
            log.debug("[scheduler_service] Broadcast failed: %s", exc)
