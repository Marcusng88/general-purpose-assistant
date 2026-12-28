"""Isolated restart tests. No provider, model, workspace or network access."""

import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from langgraph.checkpoint.base import empty_checkpoint
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from services import scheduler_service as scheduler


class PersistenceTests(unittest.IsolatedAsyncioTestCase):
    async def test_reopen_thread(self):
        with tempfile.TemporaryDirectory() as root:
            db = str(Path(root) / "threads.db")
            config = {"configurable": {"thread_id": "restart", "checkpoint_ns": ""}}
            async with AsyncSqliteSaver.from_conn_string(db) as saver:
                saved = await saver.aput(config, empty_checkpoint(), {}, {})
            async with AsyncSqliteSaver.from_conn_string(db) as saver:
                self.assertEqual((await saver.aget(config))["id"], saved["configurable"]["checkpoint_id"])

    async def test_restart(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            with patch.object(scheduler, "CRON_SCHEDULE_PATH", base / "schedule.md"), \
                 patch.object(scheduler, "HEARTBEAT_CONFIG_PATH", base / "heartbeat.md"):
                def service():
                    return scheduler.SchedulerService(None, database=base / "schedule.db")

                first = service()
                await first.start()
                await first.disable_job("heartbeat")
                await first.add_job({"id":"keep", "type":"interval", "prompt":"one",
                                     "trigger_config":{"interval_minutes":30}})
                await first.update_job("keep", {"prompt":"two"})
                await first.add_job({"id":"drop", "type":"interval", "prompt":"remove"})
                await first.remove_job("drop")
                when = datetime.now(timezone.utc) + timedelta(seconds=1)
                await first.add_job({"id":"once", "type":"oneshot", "prompt":"timer",
                                     "trigger_config":{"run_at":when.isoformat()}})
                await first.stop()
                await asyncio.sleep(0)
                second = service()
                await second.start()
                self.assertIsNone(await second.get_job("drop"))
                self.assertEqual((await second.get_job("keep"))["prompt"], "two")
                self.assertFalse((await second.get_job("heartbeat"))["enabled"])
                await asyncio.sleep(1.4)
                self.assertEqual(len(await second.get_run_history("once")), 1)
                second._record_run_start("keep")
                await second.stop()
                await asyncio.sleep(0)
                third = service()
                await third.start()
                self.assertFalse((await third.get_job("once"))["enabled"])
                self.assertIsNone((await third.get_job("once"))["next_run_time"])
                self.assertEqual(len(await third.get_run_history("once")), 1)
                self.assertEqual((await third.get_run_history("keep"))[0]["status"], "error")
                await third.stop()


if __name__ == "__main__":
    unittest.main()
