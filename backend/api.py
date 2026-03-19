"""FastAPI application factory."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from config import get_settings
from routes import router

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    from agent import build_agent, DB_PATH, backend, USING_SANDBOX, SANDBOX_HOME
    from scheduler import start_scheduler, stop_scheduler
    async with AsyncSqliteSaver.from_conn_string(str(DB_PATH)) as checkpointer:
        agent = build_agent(checkpointer)
        app.state.agent = agent
        app.state.backend = backend
        app.state.using_sandbox = USING_SANDBOX
        app.state.sandbox_home = SANDBOX_HOME
        await start_scheduler(agent, backend=backend, sandbox_home=SANDBOX_HOME)
        from scheduler import get_service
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

app.include_router(router)
