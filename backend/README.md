# Backend - General Purpose Assistant

FastAPI backend for a DeepAgents + LangGraph assistant with streaming chat, tool calls, scheduler automation, workspace file APIs, and notification SSE.

## Core Responsibilities

- Build and host the assistant graph runtime
- Stream model and tool events to clients using SSE
- Provide HITL resume and time-travel checkpoint flows
- Manage runtime workspace files
- Run and manage scheduled automation jobs
- Broadcast scheduler and system notifications

## Technology Stack

- Python 3.13+
- FastAPI + Uvicorn
- DeepAgents + LangGraph
- Gemini model via langchain-google-genai
- APScheduler for scheduling
- Optional Daytona sandbox via langchain-daytona/daytona-sdk

## Project Structure

```text
backend/
|- app/
|  \- api.py                   # FastAPI app, middleware, lifespan
|- agents/
|  |- agent.py                 # build_agent()
|  \- subagents.py             # delegated agent workers
|- config/
|  \- settings.py              # env-backed settings
|- routes/
|  |- chat.py                  # /chat, /resume, /time-travel, /threads/*
|  |- workspace.py             # workspace file APIs
|  |- scheduler.py             # scheduler control plane APIs
|  |- notifications.py         # /notifications/stream
|  \- health.py               # /health
|- schemas/
|  \- *.py                     # request/response models
|- services/
|  |- streaming.py             # LangGraph events -> SSE events
|  |- scheduler_service.py     # APScheduler + local SQLite persistence
|  |- scheduler_manager.py     # service lifecycle helpers
|  |- notifications.py         # pub/sub queues for SSE clients
|  \- sandbox.py              # local vs Daytona backend setup
|- tools/
|  \- *.py                     # web search, cron tools, local execution tools
|- workspace/                  # runtime state/memory/tasks/skills
|- workspace-template/         # bootstrap template for workspace/
|- main.py                     # entrypoint (uvicorn.run)
|- pyproject.toml
\- README.md
```

## Prerequisites

- Python 3.13+
- uv package manager (recommended)

## Setup

1. Open a shell in backend.
2. Create backend/.env.
3. Ensure backend/workspace exists.
4. Install dependencies and run server.

```powershell
cd backend
```

Create backend/.env:

```env
GOOGLE_API_KEY=your_google_api_key
TAVILY_API_KEY=your_tavily_api_key
# Optional: enables remote sandbox mode
DAYTONA_API_KEY=
```

Create runtime workspace if missing:

```powershell
Copy-Item -Recurse workspace-template workspace
```

Install and run:

```powershell
uv sync
uv run python main.py
```

Server starts on http://localhost:8000.

## Environment Variables

| Variable | Required | Default | Description |
|---|---|---|---|
| GOOGLE_API_KEY | Yes | empty | Gemini API key |
| TAVILY_API_KEY | Yes | empty | Tavily API key for web search tool |
| DAYTONA_API_KEY | No | empty | Enables Daytona-backed sandbox mode |
| CORS_ORIGINS | No | [http://localhost:3000] | Allowed frontend origins |
| HOST | No | 0.0.0.0 | Uvicorn bind host |
| PORT | No | 8000 | Uvicorn bind port |

Notes:

- If DAYTONA_API_KEY is not provided, backend runs fully in local filesystem mode.
- In sandbox mode, memory/config directories still remain local through CompositeBackend routing.

## Runtime Model

On startup, the app lifespan initializes:

- Agent graph via agents/agent.py build_agent()
- AsyncSqliteSaver for thread checkpoints in `.local/threads.db`
- Scheduler service (started automatically)

The scheduler imports definitions from:

- workspace/cron/schedule.md
- workspace/core/HEARTBEAT.md

## API Reference

### Health

- GET /health

### Chat and Threading

- POST /chat
	- Starts or continues a thread.
	- Streams SSE response.
- POST /resume
	- Resumes execution after interrupt with a decision payload.
- POST /time-travel
	- Replays from a past checkpoint.
- GET /threads/{thread_id}/history
	- Returns checkpoint metadata for time-travel UI.

### Workspace

- GET /workspace
	- Lists user-visible files.
- GET /workspace/config
	- Lists markdown/config files.
- GET /workspace/content?path=...
- PUT /workspace/content?path=...
- DELETE /workspace/content?path=...
- POST /workspace/upload
- POST /workspace/sandbox/clear
	- Sandbox-only cleanup endpoint.
- POST /workspace/sync
	- No-op in current architecture (memory is local).

### Scheduler

- GET /scheduler/status
- GET /scheduler/jobs
- POST /scheduler/jobs
- GET /scheduler/jobs/{job_id}
- PATCH /scheduler/jobs/{job_id}
- DELETE /scheduler/jobs/{job_id}
- POST /scheduler/jobs/{job_id}/run
- GET /scheduler/jobs/{job_id}/runs
- POST /scheduler/reload

### Notifications

- GET /notifications/stream
	- Long-lived SSE push stream.

Interactive docs: http://localhost:8000/docs

## Scheduler Job Model

Create payload shape:

```json
{
	"id": "optional-id",
	"name": "Optional display name",
	"type": "cron",
	"trigger_config": {
		"cron": "0 7 * * *",
		"tz": "UTC"
	},
	"prompt": "Write the daily summary.",
	"enabled": 1
}
```

Supported job types:

- cron
	- trigger_config: cron, tz
- interval
	- trigger_config: interval_minutes
- oneshot
	- trigger_config: run_at
- heartbeat
	- trigger_config: interval_minutes, start_hour, end_hour

Cron schedule import format in workspace/cron/schedule.md:

```markdown
- id: morning-brief
	cron: "0 8 * * *"
	tz: UTC
	prompt: "Generate the morning brief and notify the user."
```

## SSE Event Types

The backend streams structured events for fine-grained UI updates.

Chat stream commonly includes:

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

Notifications stream commonly includes:

- scheduler_update
- scheduler_result
- notification

## Testing

Run scheduler integration script:

```powershell
uv run python test_scheduler.py
```

## Troubleshooting

- Missing workspace folder:
	- Copy workspace-template to workspace.
- Empty or unauthorized model responses:
	- Verify GOOGLE_API_KEY is set correctly.
- Web search tool failures:
	- Verify TAVILY_API_KEY.
- Scheduler job definitions changed but no runtime update:
	- Call POST /scheduler/reload.
- Missing jobs after restart
	- Check that the same single backend process can read and write `.local/schedule.db`.
	- Job definitions and run history persist locally. Interval timing starts again on restart.
	- The scheduler marks interrupted runs as errors. Check for side effects before rerunning.
- Sandbox behavior not active:
	- Check DAYTONA_API_KEY is set before backend startup.

## Development Tips

- Use /docs for endpoint inspection and request testing.
- Use /threads/{thread_id}/history for checkpoint/time-travel debugging.
- Use /scheduler/jobs and /scheduler/jobs/{id}/runs to inspect automation behavior.
