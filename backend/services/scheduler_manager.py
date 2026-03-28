"""Scheduler manager — thin shim that delegates lifecycle to SchedulerService."""

from typing import Any

_service = None


async def start_scheduler(
    agent: Any, backend: Any = None, sandbox_home: str | None = None
) -> None:
    global _service
    from services.scheduler_service import SchedulerService

    _service = SchedulerService(agent, backend, sandbox_home)
    await _service.start()


async def stop_scheduler() -> None:
    if _service is not None:
        await _service.stop()


def get_service():
    if _service is None:
        raise RuntimeError("Scheduler not started")
    return _service
