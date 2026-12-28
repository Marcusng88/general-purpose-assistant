"""FastAPI application factory."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from config import get_settings

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    from agents.agent import build_agent, DAYTONA_BACKEND, USING_SANDBOX, SANDBOX_HOME
    from services.scheduler_manager import start_scheduler, stop_scheduler, get_service
    data = Path(__file__).resolve().parents[1] / ".local"
    data.mkdir(exist_ok=True)
    async with AsyncSqliteSaver.from_conn_string(str(data / "threads.db")) as checkpointer:
        agent = build_agent(checkpointer)
        app.state.agent = agent
        app.state.backend = DAYTONA_BACKEND
        app.state.using_sandbox = USING_SANDBOX
        app.state.sandbox_home = SANDBOX_HOME
        # Keep the scheduler database outside the agent's file workspace.
        await start_scheduler(agent, database=data / "schedule.db")
        app.state.scheduler = get_service()
        try:
            yield
        finally:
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
