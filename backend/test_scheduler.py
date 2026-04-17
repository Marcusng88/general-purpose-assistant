"""
Standalone tests for SchedulerService (cron + heartbeat).

Run from backend/ directory:
    python test_scheduler.py

Tests:
  1. Heartbeat seeding from HEARTBEAT.md
  2. add_job / list_jobs / update_job / remove_job
  3. Heartbeat update (interval, active hours)
  4. _invoke_agent retry on transient errors (500/INTERNAL)
  5. _invoke_agent fast-fail on non-transient errors
  6. Heartbeat active-hours gate (outside window → skipped)
"""

import asyncio
import json
import sys
import traceback
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

# ── Make backend importable ────────────────────────────────────────────────────
sys.path.insert(0, str(Path(__file__).parent))

from services.scheduler_service import SchedulerService

PASS = "\033[92m[PASS]\033[0m"
FAIL = "\033[91m[FAIL]\033[0m"
INFO = "\033[94m[INFO]\033[0m"

results = []


def check(name: str, cond: bool, detail: str = ""):
    tag = PASS if cond else FAIL
    msg = f"{tag} {name}"
    if detail:
        msg += f"  — {detail}"
    print(msg)
    results.append((name, cond))


# ── Mock helpers ───────────────────────────────────────────────────────────────

def _make_ai_message(text: str):
    msg = MagicMock()
    msg.type = "ai"
    msg.content = text
    return msg


def _success_agent(text: str = "Done."):
    """Agent that always succeeds."""
    agent = MagicMock()
    agent.ainvoke = AsyncMock(return_value={"messages": [_make_ai_message(text)]})
    return agent


def _failing_agent(fail_n: int, error_msg: str, success_text: str = "Recovered."):
    """Agent that raises on the first fail_n calls, then succeeds."""
    call_count = 0

    async def _ainvoke(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count <= fail_n:
            raise Exception(error_msg)
        return {"messages": [_make_ai_message(success_text)]}

    agent = MagicMock()
    agent.ainvoke = _ainvoke
    return agent, lambda: call_count


def _always_failing_agent(error_msg: str):
    """Agent that always raises."""
    async def _ainvoke(*args, **kwargs):
        raise Exception(error_msg)
    agent = MagicMock()
    agent.ainvoke = _ainvoke
    return agent


# ── Service factory ────────────────────────────────────────────────────────────

async def make_service(agent=None) -> SchedulerService:
    """Create and start a SchedulerService with an optional mock agent."""
    svc = SchedulerService(agent or _success_agent())
    # Patch broadcast so no notification import is needed
    svc._broadcast = AsyncMock()
    await svc.start()
    return svc


# ── Tests ──────────────────────────────────────────────────────────────────────

async def test_heartbeat_seeded():
    print(f"\n{INFO} Test 1: Heartbeat seeding")
    svc = await make_service()
    jobs = await svc.list_jobs()
    hb = next((j for j in jobs if j["id"] == "heartbeat"), None)
    check("heartbeat job exists after start()", hb is not None)
    if hb:
        tc = json.loads(hb["trigger_config"]) if isinstance(hb["trigger_config"], str) else hb["trigger_config"]
        check("heartbeat has interval_minutes", "interval_minutes" in tc, str(tc))
        check("heartbeat type == 'heartbeat'", hb["type"] == "heartbeat")
        check("heartbeat enabled by default", hb.get("enabled", 1) == 1)
    await svc.stop()


async def test_add_list_update_remove():
    print(f"\n{INFO} Test 2: add / list / update / remove cron job")
    svc = await make_service()

    job_def = {
        "id": "test-daily",
        "name": "Test Daily",
        "type": "cron",
        "trigger_config": {"cron": "0 8 * * *", "tz": "Asia/Kuala_Lumpur"},
        "prompt": "Say hello.",
        "enabled": 1,
    }
    added = await svc.add_job(job_def)
    check("add_job returns job dict", isinstance(added, dict) and added["id"] == "test-daily")

    jobs = await svc.list_jobs()
    ids = [j["id"] for j in jobs]
    check("job appears in list_jobs", "test-daily" in ids, str(ids))

    # update prompt
    await svc.update_job("test-daily", {"prompt": "Say goodbye."})
    job = await svc.get_job("test-daily")
    check("update_job changes prompt", job and job["prompt"] == "Say goodbye.", str(job))

    # disable
    await svc.update_job("test-daily", {"enabled": 0})
    job = await svc.get_job("test-daily")
    check("disable job sets enabled=0", job and job["enabled"] == 0)

    # remove
    await svc.remove_job("test-daily")
    jobs = await svc.list_jobs()
    check("remove_job deletes job", "test-daily" not in [j["id"] for j in jobs])

    await svc.stop()


async def test_heartbeat_update():
    print(f"\n{INFO} Test 3: heartbeat config update")
    svc = await make_service()

    await svc.update_job("heartbeat", {
        "trigger_config": json.dumps({"interval_minutes": 25, "start_hour": 9, "end_hour": 21}),
    })
    hb = await svc.get_job("heartbeat")
    tc = json.loads(hb["trigger_config"]) if isinstance(hb["trigger_config"], str) else hb["trigger_config"]
    check("heartbeat interval updated to 25", tc.get("interval_minutes") == 25, str(tc))
    check("heartbeat start_hour updated to 9", tc.get("start_hour") == 9, str(tc))
    check("heartbeat end_hour updated to 21", tc.get("end_hour") == 21, str(tc))

    await svc.stop()


async def test_invoke_agent_success():
    print(f"\n{INFO} Test 4: _invoke_agent — simple success")
    agent = _success_agent("All done!")
    svc = await make_service(agent)
    result = await svc._invoke_agent("Hello", "thread-1", "test")
    check("_invoke_agent returns content", result == "All done!", repr(result))
    await svc.stop()


async def test_invoke_agent_retry_transient():
    print(f"\n{INFO} Test 5: _invoke_agent — retries on transient 500 error")
    agent, call_count = _failing_agent(2, "500 INTERNAL SERVER ERROR", "Recovered after retry.")
    svc = await make_service(agent)

    # Speed up by patching sleep
    async def fast_sleep(n): pass
    import services.scheduler_service as _svc_mod
    orig_sleep = asyncio.sleep
    asyncio.sleep = fast_sleep

    try:
        result = await svc._invoke_agent("Retry test", "thread-2", "test-retry")
    finally:
        asyncio.sleep = orig_sleep

    check("result returned after retry", result == "Recovered after retry.", repr(result))
    check("agent called 3 times (2 failures + 1 success)", call_count() == 3, f"calls={call_count()}")
    await svc.stop()


async def test_invoke_agent_all_transient_fail():
    print(f"\n{INFO} Test 6: _invoke_agent — fails after 3 transient attempts")
    agent = _always_failing_agent("500 INTERNAL ERROR — quota exceeded")
    svc = await make_service(agent)

    real_sleep = asyncio.sleep
    async def fast_sleep(n): pass
    asyncio.sleep = fast_sleep

    raised = False
    try:
        await svc._invoke_agent("Fail test", "thread-3", "test-allfail")
    except Exception as exc:
        raised = True
        check("exception re-raised after all retries", "500" in str(exc), str(exc))
    finally:
        asyncio.sleep = real_sleep  # restore the real sleep

    check("exception was raised", raised)
    await svc.stop()


async def test_invoke_agent_non_transient_fail():
    print(f"\n{INFO} Test 7: _invoke_agent — fast-fail on non-transient error")
    call_count = 0

    async def _ainvoke(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        raise Exception("400 Bad Request: invalid prompt")

    agent = MagicMock()
    agent.ainvoke = _ainvoke
    svc = await make_service(agent)

    raised = False
    try:
        await svc._invoke_agent("Bad prompt", "thread-4", "test-nontransient")
    except Exception as exc:
        raised = True
        check("non-transient error raised immediately", "400" in str(exc), str(exc))

    check("agent called only once (no retry)", call_count == 1, f"calls={call_count}")
    check("exception was raised", raised)
    await svc.stop()


async def test_run_now():
    print(f"\n{INFO} Test 8: run_now triggers job execution")
    agent = _success_agent("Job ran manually.")
    svc = await make_service(agent)

    # Add a test job
    await svc.add_job({
        "id": "manual-test",
        "type": "cron",
        "trigger_config": {"cron": "0 0 1 1 *", "tz": "UTC"},  # never fires naturally
        "prompt": "Run now test.",
        "enabled": 1,
    })

    await svc.run_now("manual-test")
    # Yield once to let the task start, then wait for completion
    await asyncio.sleep(0)
    await asyncio.sleep(1.0)

    history = await svc.get_run_history("manual-test")
    check("run_now creates a run history entry", len(history) > 0, f"entries={len(history)}")
    if history:
        check("run status is 'ok'", history[0]["status"] == "ok", str(history[0]))

    await svc.stop()


async def test_heartbeat_outside_active_hours():
    print(f"\n{INFO} Test 9: heartbeat skipped outside active hours")
    svc = await make_service()

    # Set active hours to an impossible window (0:00–0:00)
    await svc.update_job("heartbeat", {
        "trigger_config": json.dumps({"interval_minutes": 30, "start_hour": 0, "end_hour": 0}),
    })

    hb = svc._jobs["heartbeat"]
    # Manually fire _execute_job as if scheduler triggered it
    await svc._execute_job("heartbeat", hb["prompt"], "heartbeat", manual=False)

    # Since we patched _broadcast, check it was called with 'skipped' or 'finished'
    # The key check: no agent call should happen outside active hours
    history = await svc.get_run_history("heartbeat")
    skipped = [r for r in history if r["status"] == "skipped"]
    check("heartbeat run recorded as 'skipped' outside active hours", len(skipped) > 0,
          f"history={[r['status'] for r in history]}")

    await svc.stop()


async def test_get_status():
    print(f"\n{INFO} Test 10: get_status returns expected shape")
    svc = await make_service()
    status = await svc.get_status()
    check("status.running is True", status.get("running") is True, str(status))
    check("status.job_count >= 1 (at least heartbeat)", status.get("job_count", 0) >= 1, str(status))
    check("status has last_heartbeat key", "last_heartbeat" in status)
    check("status has next_heartbeat key", "next_heartbeat" in status)
    await svc.stop()


# ── Runner ─────────────────────────────────────────────────────────────────────

async def main():
    print("=" * 60)
    print("  Scheduler Service — Cron & Heartbeat Test Suite")
    print("=" * 60)

    tests = [
        test_heartbeat_seeded,
        test_add_list_update_remove,
        test_heartbeat_update,
        test_invoke_agent_success,
        test_invoke_agent_retry_transient,
        test_invoke_agent_all_transient_fail,
        test_invoke_agent_non_transient_fail,
        test_run_now,
        test_heartbeat_outside_active_hours,
        test_get_status,
    ]

    for t in tests:
        try:
            await t()
        except Exception:
            print(f"{FAIL} {t.__name__} raised an unexpected exception:")
            traceback.print_exc()
            results.append((t.__name__, False))

    passed = sum(1 for _, ok in results if ok)
    total = len(results)
    print("\n" + "=" * 60)
    print(f"  Results: {passed}/{total} checks passed")
    if passed == total:
        print(f"  \033[92mAll tests passed!\033[0m")
    else:
        failed = [name for name, ok in results if not ok]
        print(f"  \033[91mFailed:\033[0m {', '.join(failed)}")
    print("=" * 60)
    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    asyncio.run(main())
