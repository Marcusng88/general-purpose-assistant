# General Purpose Assistant

**[Open Nexus in your browser](https://general-purpose-assistant.vercel.app/)** · No signup, API key or installation.

Nexus combines streaming chat, checkpoint history, a file workspace and scheduled jobs. The browser build uses the original Next.js pages, React components and styling. It runs a small text model on the visitor’s CPU. The private installation retains FastAPI, DeepAgents, LangGraph and the original provider integrations.

[![Nexus lists a reading reminder and a recurring AI task alongside the chat workspace.](docs/screenshots/scheduler.png)](https://general-purpose-assistant.vercel.app/)

<details>
<summary>View the weekly AI prompt settings</summary>

![A weekly prompt asks for reading group questions every Monday at 9 am in Kuala Lumpur.](docs/screenshots/weekly-prompt.png)

</details>

## Optional cloud storage

Choose **Cloud** and **Enable cloud saves** to create a private copy on Neon Postgres. Save message history, text files and scheduled jobs. Model inference and job execution stay in the open browser tab. A cloud copy does not run jobs remotely.

The browser encrypts the copy before upload and keeps the key in this browser profile. **Restore** replaces local work. **Delete cloud copy** stops syncing and removes the server copy. Local reset and disconnect are separate actions. Clearing site data loses the key. Each copy is limited to 260 KB and expires seven days after the last save. If the connection fails, the app still works locally. See [setup and tests](neon/README.md).

<details>
<summary>View the cloud save and restore controls</summary>

![Cloud storage dialog after saving to Neon](docs/neon-workspace.png)

</details>

## Try the browser workflow

1. Open **Sandbox**, select `notes.txt`, edit the text, save and reload. **Pull** refreshes this browser’s file list. You can also upload, download and remove text files.
2. Open **Scheduler** and select **+ New task**. Type a reminder and save it for ten seconds from now. Expand the row to edit it. Reload, reopen Scheduler and select **Complete** when due. Switch a job off to cancel it. Expand it to inspect run history.
3. For **Action**, choose **Run AI prompt**. Try “Write a short invitation to a picnic in the park.” Leave the tab open. The result appears in chat and the job’s run history.
4. Ask “Explain why a rainbow appears after rain in two sentences.” Try **Edit**, **Regenerate** and **History**. Select a checkpoint to restore that conversation state. **New chat** clears the current thread. **Reset** clears this browser’s jobs, files, chat and checkpoints and restores the starter files. Cached runtime assets can remain.

The clean Chrome check on the public URL covered file editing, timed reminders, cancellation, schedule import, an offline failure followed by a real AI retry, chat, checkpoint restore and reset. The model drafted an invitation but stopped mid-sentence. Its rainbow explanation was inaccurate and exceeded two sentences. Treat generated text as a draft.

## Scope and limits

| Feature | Public browser build | Private installation |
|---|---|---|
| Chat | Streaming text, queue, edit, regenerate and checkpoints | Gemini via DeepAgents and LangGraph |
| Writing and research | Short text and user-supplied excerpts. Check claims independently. | Provider tools and subagents |
| Sandbox | Browser-only text files. No executable previews. | Workspace files, optional Daytona sandbox |
| Jobs | Once, interval, five-field cron, active-hour heartbeat and manual runs | APScheduler, agent tools and background jobs while the host runs |
| Web search and code execution | Unavailable. No credentials, shell, account access or external actions. | Requires trusted local setup and appropriate providers |

- **Model.** [SmolLM2-135M-Instruct](https://huggingface.co/HuggingFaceTB/SmolLM2-135M-Instruct) (Apache 2.0), revision `12fd25f77366fa6b3b4b768ec3050bf629380bac`. Transformers.js 3.8.1 runs 8-bit ONNX weights on one WebAssembly CPU thread. First AI use downloads about 162 MB from the app origin. The build verifies the model SHA-256 and splits it into 33 cacheable parts. Reminders need no model.
- **Quality.** Use short English prompts. This small model can miss instructions, invent claims or repeat itself. It cannot verify facts or operate tools. Maximum 1,200 characters with text attachments, 320 per scheduled prompt and 80 new tokens per answer. Chat includes up to two preceding messages. Scheduled prompts run independently. Create jobs through Scheduler.
- **Storage.** Local storage belongs to this site and browser profile. Anyone sharing the profile can see it. Up to 10 checkpoints with 40 messages each, 12 text files (32 KB per upload), 20 jobs and 10 recent runs per job. Clearing site data erases them. By default, prompts, file contents and jobs stay on the device.
- **Timing.** One tab owns the queue. Background throttling and sleep can delay runs. No execution or alerts while closed. Overdue jobs run once on return. Interrupted or failed AI jobs retry once after six seconds. Use **Run now** to retry manually. Heartbeat uses local active hours. Cron uses the specified time zone and Sunday as weekday 0. **Reload** imports new IDs from the narrow `cron/schedule.md` format shown below.
- **Resources.** Use a recent browser with Web Locks, WebAssembly SIMD, storage enabled and several hundred MB of free memory. Cache eviction can require another download. Reopening the public site offline is not guaranteed. Vercel Hobby quotas apply to builds and bandwidth. No inference API billing.

## Build the browser edition locally

Use Node.js 22.18+ and Python 3. The build downloads public model assets and licenses. Run these commands from the repository root.

```powershell
cd frontend
npm ci --ignore-scripts
node --test --test-concurrency=1 portfolio/schedule.test.mjs
npm run build:browser
# Substitute the exact output directory printed at the end of the build.
python -m http.server 4173 --bind 127.0.0.1 --directory .nexus-build-XXXXXX/out
```

Open [localhost:4173](http://localhost:4173/). Keep the generated folder for offline local use. The browser build copies only the page sources, components and build configuration into a fresh directory. It excludes the Next API proxy, the Python backend, service keys and runtime workspace.

With Playwright available to Node and Chrome installed, run `node portfolio/check.cjs http://localhost:4173/` in a second terminal from `frontend`. The test uses a disposable browser profile and temporarily disconnects that profile to test retries. For Vercel, stage only the frontend sources without the API folder, secrets or local outputs. Use `portfolio/vercel.json` as the staging root configuration. Only `browser-dist` is served.

## Full local application

Keep the full application on a trusted machine. Its tools may read or modify files, execute code and contact external services. The original Gemini, search and optional sandbox integrations require separate credentials and may incur charges. The public demo never calls them.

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
|  |- portfolio/            # on-device runtime, export and browser tests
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
HOST=127.0.0.1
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

Run a single backend process. The API stores thread checkpoints in `backend/.local/threads.db` and scheduler definitions and run history in `backend/.local/schedule.db`. Protect both SQLite files as private data. The file workspace stays separate. Existing in-memory sessions have no prior disk snapshot to import.

The scheduler registers enabled jobs on startup. Interval timers restart from startup and missed recurring runs are not backfilled. Scheduled one-shots disable at dispatch. A restart marks interrupted runs as errors instead of repeating tool calls. Review side effects before a manual rerun. Jobs imported from the schedule file can return if their definitions remain there.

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
uv run python test_local_storage.py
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
