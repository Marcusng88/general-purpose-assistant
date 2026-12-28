# Backend Architecture

## Overview

A **streaming AI agent backend** built with FastAPI. The frontend connects via REST + SSE. The agent (Google Gemini) runs inside a DeepAgents + LangGraph runtime with persistent memory, tool use, scheduling, and optional remote sandboxing.

---

## High-Level Diagram

```
┌─────────────────────────────────────────────────────────────────┐
│                          FRONTEND                               │
│                     (localhost:3000)                            │
└────────────┬──────────────────────────────┬────────────────────┘
             │ HTTP / SSE                    │ SSE
             ▼                              ▼
┌─────────────────────────────────────────────────────────────────┐
│                     FastAPI  (port 8000)                        │
│                        app/api.py                               │
│                                                                 │
│   ┌───────────┐  ┌───────────┐  ┌──────────────┐  ┌────────┐  │
│   │ /chat     │  │/workspace │  │  /scheduler  │  │/health │  │
│   │ /resume   │  │           │  │              │  │        │  │
│   │/time-travel│ └───────────┘  └──────────────┘  └────────┘  │
│   │ /threads  │                                                 │
│   └─────┬─────┘  ┌───────────────────────────┐                 │
│         │        │    /notifications/stream   │                 │
│         │        │    (SSE push channel)      │                 │
│         │        └────────────┬──────────────┘                 │
└─────────┼─────────────────────┼───────────────────────────────-┘
          │                     │
          ▼                     │ broadcast()
┌─────────────────────┐         │
│   Agent Runtime     │         │
│   agents/agent.py   │         │
│                     │    ┌────▼────────────────────┐
│  ┌───────────────┐  │    │   SchedulerService      │
│  │  Gemini LLM   │  │    │ services/scheduler_     │
│  │  (3-flash)    │  │    │ service.py              │
│  └───────────────┘  │    │                         │
│                     │    │  APScheduler engine     │
│  ┌───────────────┐  │    │  cron / interval /      │
│  │MemoryMiddleware│ │    │  oneshot / heartbeat    │
│  │ (loads core/) │  │    │                         │
│  └───────────────┘  │    │  → calls agent.ainvoke()│
│                     │    │  → publishes to notifs  │
│  ┌───────────────┐  │    └─────────────────────────┘
│  │  Subagents    │  │
│  │(parallel tasks)│ │
│  └───────────────┘  │
│                     │
│  ┌───────────────┐  │
│  │    Tools      │  │
│  │ web_search    │  │
│  │ run_code      │  │
│  │ run_script    │  │
│  └───────────────┘  │
│                     │
│  ┌───────────────┐  │
│  │  LangGraph    │  │
│  │    SQLite     │  │   ← thread checkpoints on local disk
│  │  (checkpoints)│  │   ← enables time-travel & HITL
│  └───────────────┘  │
└──────────┬──────────┘
           │
           ▼
┌──────────────────────────────────────────────────────────┐
│                  Storage Layer                           │
│                services/sandbox.py                       │
│                (CompositeBackend)                        │
│                                                          │
│   ┌──────────────────────┐  ┌────────────────────────┐  │
│   │  Local Filesystem    │  │   Daytona Sandbox      │  │
│   │  (FilesystemBackend) │  │   (optional, remote)   │  │
│   │                      │  │                        │  │
│   │  workspace/          │  │  Code execution env    │  │
│   │   ├── core/          │  │  (if DAYTONA_API_KEY   │  │
│   │   ├── memory/        │  │   is set)              │  │
│   │   ├── tasks/         │  │                        │  │
│   │   ├── cron/          │  └────────────────────────┘  │
│   │   ├── skills/        │                              │
│   │   └── state/         │                              │
│   └──────────────────────┘                              │
└──────────────────────────────────────────────────────────┘
```

---

## Module Breakdown

### 1. Entry & App Setup
```
main.py                  → uvicorn entrypoint
app/api.py               → FastAPI factory, lifespan (startup/shutdown)
config/settings.py       → Pydantic settings from .env
```

### 2. Routes (API Layer)
```
routes/__init__.py       → aggregates all routers
routes/chat.py           → POST /chat, /resume, /time-travel | GET /threads/:id/history
routes/workspace.py      → GET/PUT/DELETE /workspace/content, POST /upload
routes/scheduler.py      → CRUD /scheduler/jobs, POST /run, GET /runs
routes/notifications.py  → GET /notifications/stream  (SSE long-poll)
routes/health.py         → GET /health
routes/deps.py           → shared DI: AgentDep, SandboxDep, SchedulerDep
```

### 3. Schemas (Data Contracts)
```
schemas/chat.py          → ChatRequest, ResumeRequest, TimeTravelRequest, AttachmentItem
schemas/scheduler.py     → SchedulerJobCreate, SchedulerJobPatch, SchedulerStatusResponse
schemas/health.py        → HealthResponse
```

### 4. Agent System
```
agents/agent.py          → build_agent() factory
  ├── Model              → ChatGoogleGenerativeAI (gemini-3-flash-preview)
  ├── MemoryMiddleware   → reads workspace/core/*.md → prepended as system context
  ├── AsyncSqliteSaver   → LangGraph SQLite checkpointer (time-travel, HITL)
  ├── InMemoryStore      → agent key-value state
  ├── Skills             → loaded from workspace/skills/
  └── Subagents          → agents/subagents.py (parallel task workers)

agents/subagents.py      → generic subagent definition for delegation
```

### 5. Tools
```
tools/__init__.py
  ├── web_search(query)            → Tavily API, top 5 results
  ├── run_code(code)               → subprocess Python, 30s timeout
  └── run_script(path, args)       → script file runner, 120s timeout (skills)
```

### 6. Services
```
services/streaming.py
  ├── stream_agent_events()        → LangGraph events → typed SSE events
  └── ArtifactStreamParser         → state machine: extracts <artifact>/<svg> mid-stream
      └── emits: artifact_start, artifact_chunk, artifact_end

services/notifications.py
  ├── subscribe() / unsubscribe()  → per-client asyncio.Queue
  └── broadcast(message)           → fan-out to all connected SSE clients

services/scheduler_service.py
  ├── APScheduler engine
  ├── Job types: cron, interval, oneshot, heartbeat
  ├── SQLite job definitions and run history in backend/.local/schedule.db
  ├── Semaphores: 1 heartbeat, 3 cron (concurrency limits)
  ├── _execute_job() → agent.ainvoke(prompt) → broadcast result
  └── reload_from_file() → reads workspace/cron/schedule.md

services/sandbox.py (CompositeBackend)
  ├── Local paths (core/, memory/, tasks/, skills/) → FilesystemBackend
  └── Other paths → DaytonaSandbox (remote) | FilesystemBackend (local fallback)
```

### 7. Workspace (Agent Memory on Disk)
```
workspace/
├── core/
│   ├── AGENTS.md        ← agent instructions
│   ├── SOUL.md          ← personality/values
│   ├── IDENTITY.md      ← who the agent is
│   ├── USER.md          ← user profile
│   ├── HEARTBEAT.md     ← heartbeat job instructions
│   └── CRON.md          ← scheduled task context
├── memory/              ← long-term memory files
├── tasks/               ← active.md, backlog.md, completed.md
├── cron/                ← schedule.md (scheduler reads this on reload)
├── skills/              ← custom skill scripts (.py + SKILL.md)
├── planning/            ← current_plan.md, weekly_plan.md
├── reflection/          ← lessons.md, mistakes.md
└── state/               ← agent state blobs
```

---

## Request Lifecycle: Chat Message

```
Frontend
  │
  │  POST /chat  { message, thread_id? }
  ▼
routes/chat.py
  │  ChatRequest validated
  │
  ▼
services/streaming.py → stream_agent_events()
  │  astream_events() on LangGraph graph
  │
  ├── MemoryMiddleware fires first
  │     → reads core/AGENTS.md, SOUL.md, etc.
  │     → prepends as system message
  │
  ├── Gemini LLM processes
  │     → may call tools (web_search, run_code)
  │     → may spawn subagent
  │     → may request HITL interrupt
  │
  ├── ArtifactStreamParser
  │     → scans token stream for <artifact> / <svg>
  │     → emits artifact_* events inline
  │
  ├── LangGraph saves checkpoint (AsyncSqliteSaver)
  │
  └── SSE events sent to frontend:
        thread_id → token → tool_start → tool_end
        → artifact_start → artifact_chunk → artifact_end
        → checkpoint → done
```

---

## Request Lifecycle: Scheduler Job

```
APScheduler (cron trigger fires)
  │
  ▼
SchedulerService._execute_job(job)
  │  acquire semaphore (1 or 3 slots)
  │
  ▼
agent.ainvoke(job.prompt, config={thread_id})
  │  full agent run (tools, memory, etc.)
  │
  ▼
notifications.broadcast({type:"job_complete", job_id, result})
  │
  ▼
/notifications/stream SSE clients (frontend)
```

---

## Technology Stack

| Layer | Technology |
|---|---|
| Web framework | FastAPI + Uvicorn |
| AI framework | DeepAgents + LangGraph |
| LLM | Google Gemini 3-Flash |
| Scheduling | APScheduler |
| Web search | Tavily API |
| Remote sandbox | Daytona (optional) |
| Data validation | Pydantic v2 |
| Async I/O | asyncio, aiofiles, aiohttp |
| Streaming | Server-Sent Events (SSE) |
| Checkpointing | LangGraph AsyncSqliteSaver in backend/.local/threads.db |
