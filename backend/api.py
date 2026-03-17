"""FastAPI application factory."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from config import get_settings
from router import router

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Import agent inside lifespan so it initialises after .env is loaded
    from agent import agent as _agent

    app.state.agent = _agent
    yield


app = FastAPI(title="General Purpose Assistant API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)
