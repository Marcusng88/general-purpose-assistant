from pathlib import Path

from deepagents import create_deep_agent, MemoryMiddleware
from deepagents.backends.filesystem import FilesystemBackend
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.checkpoint.memory import MemorySaver
from langgraph.store.memory import InMemoryStore

from config import get_settings
from tools import web_search, run_code, run_script
from subagents import research_agent, code_agent, writing_agent

# Workspace is the agent's sandboxed directory — all file operations are jailed here
WORKSPACE = str(Path(__file__).parent / "workspace")

backend = FilesystemBackend(root_dir=WORKSPACE, virtual_mode=True)

store = InMemoryStore()

middleware = MemoryMiddleware(
    backend=backend,
    sources=[
        "AGENTS.md",
        "SOUL.md",
    ],
)

model = ChatGoogleGenerativeAI(
    model="gemini-3.1-flash-lite-preview",
    google_api_key=get_settings().google_api_key,
    streaming=True,
)

agent = create_deep_agent(
    model=model,
    system_prompt=(
        "You are a general-purpose assistant with a soul. Follow AGENTS.md. "
        "CRITICAL RULES: "
        "(1) Never narrate your internal process — do not write 'I will...', 'I've started...', 'My next step is...' in your response. Go straight to the result. "
        "(2) write_todos is for complex multi-step tasks ONLY (3+ distinct phases). "
        "NEVER call write_todos for: visualizations, simple questions, single-step tasks, or anything you can do in one action. "
        "After any write_todos call, you MUST immediately take the NEXT action — never stop after write_todos. "
        "(3) VISUALIZATION CAPABILITY: You CAN and MUST create diagrams, charts, and visual outputs by emitting artifact tags directly in your response text. "
        "For diagrams/flowcharts/architecture: output <artifact type=\"svg\" title=\"...\"><svg ...>...</svg></artifact>. "
        "For charts/interactive visuals: output <artifact type=\"html\" title=\"...\"><!DOCTYPE html>...</artifact>. "
        "NEVER say you cannot create visualizations. Load the svg-artifact or html-artifact skill first, then emit the artifact tag. "
        "The artifact tags are parsed by the system and rendered as visual output in the UI — this IS how you create visuals. "
        "(4) For any visualization request: skip write_todos entirely. Immediately load the skill, then produce the artifact. "
    ),
    tools=[web_search, run_code, run_script],
    middleware=[middleware],
    subagents=[research_agent, code_agent, writing_agent],
    skills=["skills/"],
    backend=backend,
    store=store,
    checkpointer=MemorySaver(),
)
