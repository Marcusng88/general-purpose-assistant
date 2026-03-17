from pathlib import Path

from deepagents import create_deep_agent, MemoryMiddleware
from deepagents.backends.filesystem import FilesystemBackend
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.checkpoint.memory import MemorySaver
from langgraph.store.memory import InMemoryStore

from config import get_settings
from tools import web_search, run_code
from subagents import research_agent, code_agent, writing_agent

# Project root is one level up from backend/
ROOT = str(Path(__file__).parent.parent)

backend = FilesystemBackend(root_dir=ROOT, virtual_mode=True)

store = InMemoryStore()

middleware = MemoryMiddleware(
    backend=backend,
    sources=[
        "backend/AGENTS.md",
        "backend/SOUL.md",
    ],
)

model = ChatGoogleGenerativeAI(
    model="gemini-2.5-flash-lite",
    google_api_key=get_settings().google_api_key,
    streaming=True,
)

agent = create_deep_agent(
    model=model,
    system_prompt="You are a general-purpose assistant with a soul. Follow AGENTS.md.",
    tools=[web_search, run_code],
    middleware=[middleware],
    subagents=[research_agent, code_agent, writing_agent],
    skills=["backend/skills/"],
    store=store,
    checkpointer=MemorySaver(),
)
