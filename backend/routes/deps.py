"""Shared FastAPI dependencies."""

from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request


def get_agent(request: Request) -> Any:
    """Resolve the compiled agent from application state."""
    return request.app.state.agent


def get_scheduler(request: Request) -> Any:
    """Resolve the SchedulerService; raises 503 if not started."""
    svc = getattr(request.app.state, "scheduler", None)
    if svc is None:
        raise HTTPException(status_code=503, detail="Scheduler not available")
    return svc


@dataclass
class SandboxState:
    using_sandbox: bool
    sandbox_home: str | None
    backend: Any


def get_sandbox_state(request: Request) -> SandboxState:
    """Extract sandbox mode flags from application state."""
    return SandboxState(
        using_sandbox=getattr(request.app.state, "using_sandbox", False),
        sandbox_home=getattr(request.app.state, "sandbox_home", None),
        backend=getattr(request.app.state, "backend", None),
    )


AgentDep = Annotated[Any, Depends(get_agent)]
SchedulerDep = Annotated[Any, Depends(get_scheduler)]
SandboxDep = Annotated[SandboxState, Depends(get_sandbox_state)]
