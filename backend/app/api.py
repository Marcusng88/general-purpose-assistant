"""FastAPI application factory."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from langgraph.checkpoint.memory import MemorySaver

from config import get_settings

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    from agents.agent import build_agent, DAYTONA_BACKEND, USING_SANDBOX, SANDBOX_HOME
    from services.scheduler_manager import start_scheduler, stop_scheduler, get_service
    checkpointer = MemorySaver()
    agent = build_agent(checkpointer)
    app.state.agent = agent
    # Workspace routes use the raw Daytona backend (or None in local mode)
    app.state.backend = DAYTONA_BACKEND
    app.state.using_sandbox = USING_SANDBOX
    app.state.sandbox_home = SANDBOX_HOME
    # cron/schedule.md is now always local — pass no backend to scheduler
    await start_scheduler(agent, backend=None, sandbox_home=None)
    app.state.scheduler = get_service()
    yield
    await stop_scheduler()


app = FastAPI(title="General Purpose Assistant API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

from routes import router
app.include_router(router)
