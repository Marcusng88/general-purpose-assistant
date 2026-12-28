"""Scheduler manager — thin shim that delegates lifecycle to SchedulerService."""

from typing import Any
from pathlib import Path

_service = None


async def start_scheduler(
    agent: Any, backend: Any = None, sandbox_home: str | None = None,
    *, database: Path | None = None,
) -> None:
    global _service
    from services.scheduler_service import SchedulerService

    _service = SchedulerService(agent, backend, sandbox_home, database=database)
    await _service.start()


async def stop_scheduler() -> None:
    if _service is not None:
        await _service.stop()


def get_service():
    if _service is None:
        raise RuntimeError("Scheduler not started")
    return _service
