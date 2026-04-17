# General Purpose Assistant

Ai assistant with a streaming chat UI, tool usage, scheduler automation, and persistent workspace memory. For experimental and educational purpose.

## What This Project Includes

- FastAPI backend powered by DeepAgents and LangGraph
- Next.js frontend with SSE-based streaming chat experience
- Tool orchestration (web search, code/script execution, cron management)
- Scheduler with cron, interval, oneshot, and heartbeat jobs
- Workspace memory and planning files under backend/workspace
- Optional Daytona sandbox runtime for remote execution

## Architecture At A Glance

- Backend API and agent runtime: backend
- Frontend app and API proxy: frontend
- Runtime agent workspace: backend/workspace
- Workspace starter template: backend/workspace-template
- Technical deep dive: ARCHITECTURE.md

For a backend-first architecture walkthrough, see [ARCHITECTURE.md](ARCHITECTURE.md).

## Repository Layout

```text
.
|- backend/
|  |- app/                  # FastAPI app factory
|  |- routes/               # API route handlers
|  |- services/             # streaming, scheduler, notifications, sandbox
|  |- agents/               # deep agent + subagents
|  |- tools/                # tool implementations
|  |- schemas/              # request/response models
|  |- workspace/            # runtime memory/state/tasks/skills (local)
|  |- workspace-template/   # bootstrap template for workspace/
|  |- pyproject.toml
|  \- README.md
|- frontend/
|  |- app/                  # Next.js App Router + backend proxy route
|  |- components/           # chat/scheduler UI
|  |- package.json
|  \- README.md
|- ARCHITECTURE.md
\- README.md
```

## Prerequisites

- Python 3.13+
- Node.js 20+
- npm 10+
- uv (recommended for backend dependency management)

## Quick Start

1. Clone and open the project.
2. Configure backend environment variables.
3. Start backend.
4. Start frontend.

### 1) Backend Setup

```powershell
cd backend
```

Create backend/.env:

```env
GOOGLE_API_KEY=your_google_api_key
TAVILY_API_KEY=your_tavily_api_key
# Optional: enable Daytona sandbox mode
DAYTONA_API_KEY=
```

Initialize workspace on first run (if backend/workspace is missing):

```powershell
Copy-Item -Recurse workspace-template workspace
```

Install dependencies and run:

```powershell
uv sync
uv run python main.py
```

Backend runs at http://localhost:8000.

### 2) Frontend Setup

```powershell
cd ../frontend
npm install
```

Optional frontend/.env.local:

```env
BACKEND_URL=http://localhost:8000
```

Run frontend:

```powershell
npm run dev
```

Frontend runs at http://localhost:3000.

## Configuration

Backend settings are loaded from backend/.env via Pydantic settings.

| Variable | Required | Default | Purpose |
|---|---|---|---|
| GOOGLE_API_KEY | Yes | empty | Gemini model authentication |
| TAVILY_API_KEY | Yes | empty | Web search tool authentication |
| DAYTONA_API_KEY | No | empty | Enables remote sandbox mode |
| HOST | No | 0.0.0.0 | Backend bind address |
| PORT | No | 8000 | Backend port |

Frontend variables:

| Variable | Required | Default | Purpose |
|---|---|---|---|
| BACKEND_URL | No | http://localhost:8000 | Server-side proxy target for frontend API route |

## API Overview

Base backend URL: http://localhost:8000

- Health
  - GET /health
- Chat and thread state
  - POST /chat
  - POST /resume
  - POST /time-travel
  - GET /threads/{thread_id}/history
- Workspace files
  - GET /workspace
  - GET /workspace/config
  - GET /workspace/content?path=...
  - PUT /workspace/content?path=...
  - DELETE /workspace/content?path=...
  - POST /workspace/upload
  - POST /workspace/sandbox/clear
  - POST /workspace/sync
- Scheduler
  - GET /scheduler/status
  - GET /scheduler/jobs
  - POST /scheduler/jobs
  - GET /scheduler/jobs/{job_id}
  - PATCH /scheduler/jobs/{job_id}
  - DELETE /scheduler/jobs/{job_id}
  - POST /scheduler/jobs/{job_id}/run
  - GET /scheduler/jobs/{job_id}/runs
  - POST /scheduler/reload
- Notifications
  - GET /notifications/stream

Interactive API docs: http://localhost:8000/docs

## Streaming Event Model

The chat endpoint streams SSE events consumed by the frontend. Common event types:

- thread_id
- token
- reasoning
- subagent_token
- tool_start
- tool_end
- artifact_start
- artifact_chunk
- artifact_end
- checkpoint
- interrupt
- done
- error

Notification stream emits scheduler and server-push events such as:

- scheduler_update
- scheduler_result
- notification

## Scheduler Notes

Scheduler jobs are managed in memory and reset on backend restart.

Job types:

- cron
- interval
- oneshot
- heartbeat

Scheduler can also import cron jobs from backend/workspace/cron/schedule.md via POST /scheduler/reload.

Minimal cron file pattern used by importer:

```markdown
- id: daily-summary
  cron: "0 7 * * *"
  tz: UTC
  prompt: "Write and send a daily summary."
```

## Development Workflow

Run backend tests:

```powershell
cd backend
uv run python test_scheduler.py
```

Build frontend for production:

```powershell
cd frontend
npm run build
npm run start
```

## Troubleshooting

- Missing backend/workspace folder:
  - Copy backend/workspace-template to backend/workspace.
- Frontend cannot connect to backend:
  - Check backend is running on port 8000 or set frontend/.env.local BACKEND_URL.
- CORS issues in browser:
  - Verify backend/config/settings.py allows your frontend origin.
- Scheduler changes in schedule.md not taking effect:
  - Call POST /scheduler/reload.
- Sandbox endpoints unavailable:
  - Expected unless DAYTONA_API_KEY is configured.

## Additional Docs

- Backend-specific setup and API reference: [backend/README.md](backend/README.md)
- Frontend-specific setup and UI behavior: [frontend/README.md](frontend/README.md)
