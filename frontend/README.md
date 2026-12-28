# Frontend - General Purpose Assistant

Next.js frontend for the General Purpose Assistant. It provides a streaming chat interface, scheduler control panel, workspace file browser/editor, and notification banners.

**[Open the public Nexus app](https://general-purpose-assistant.vercel.app/)**. The browser edition uses these same components with a local WebAssembly worker, browser storage and a tab-based scheduler. It excludes the API proxy and private tool runtime. See the [browser instructions and limits](../README.md#scope-and-limits) before building with `npm run build:browser`.

The rest of this document covers the full local frontend with FastAPI.

## Highlights

- Streaming assistant chat over SSE
- Tool call and subagent step visualization
- Artifact rendering support (HTML and SVG)
- File attachment support in chat input
- Thread persistence and history/time-travel controls
- Scheduler panel with run-now, toggle, reload, and run history
- Workspace browser with file open/edit/delete/upload flows
- Notification stream support from backend events

## Tech Stack

- Next.js 15 (App Router)
- React 19
- TypeScript
- Tailwind CSS
- react-markdown + remark-gfm
- react-syntax-highlighter

## Project Structure

```text
frontend/
|- app/
|  |- api/[...path]/route.ts    # Proxy all frontend API calls to backend
|  |- layout.tsx                # Root layout
|  |- page.tsx                  # Main app page
|  |- globals.css               # Global styles
|  |- error.tsx                 # Route-level error UI
|  |- global-error.tsx          # App-level error UI
|  |- loading.tsx               # Route loading UI
|  \- not-found.tsx            # 404 page
|- components/
|  |- ChatInterface.tsx         # Main interaction shell
|  |- MessageBubble.tsx         # Message rendering and artifacts
|  \- SchedulerPanel.tsx       # Scheduler management UI
|- package.json
|-- tsconfig.json
\- README.md
```

## Prerequisites

- Node.js 20+
- npm 10+
- Running backend server (default http://localhost:8000)

## Setup

Install dependencies:

```powershell
cd frontend
npm install
```

Create optional frontend/.env.local:

```env
BACKEND_URL=http://localhost:8000
```

Run dev server:

```powershell
npm run dev
```

Open http://localhost:3000.

## Scripts

- npm run dev
- npm run build
- npm run start
- npm run lint

## Backend Proxy Behavior

The frontend does not call backend endpoints directly from the browser. Instead it uses:

- app/api/[...path]/route.ts

This route:

- Forwards method, headers, query string, and request body
- Proxies to BACKEND_URL (or http://localhost:8000 by default)
- Preserves streaming responses (important for SSE)
- Applies no-cache headers for real-time behavior

Example:

- Frontend request to /api/chat is proxied to {BACKEND_URL}/chat

## UI Architecture

Main interaction container:

- components/ChatInterface.tsx

Key responsibilities:

- Sends chat, resume, and time-travel requests
- Parses and applies SSE event updates incrementally
- Maintains thread id in localStorage
- Handles queued messages while stream is active
- Subscribes to /api/notifications/stream for push notifications
- Loads workspace files and scheduler data for side panels

Scheduler side panel:

- components/SchedulerPanel.tsx

Key actions:

- Load current jobs
- Toggle enable/disable
- Trigger run now
- Reload jobs from schedule.md
- Inspect per-job run history

## Event Handling

Chat stream commonly processes these event types:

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

Notification stream commonly processes:

- scheduler_update
- scheduler_result
- notification

## Production Build

```powershell
npm run build
npm run start
```

For deployment, ensure the runtime has a reachable BACKEND_URL.

## Troubleshooting

- Empty chat stream or failed requests:
  - Confirm backend is running and BACKEND_URL is correct.
- CORS issues:
  - Usually avoided by proxy route; verify backend cors_origins if direct calls are introduced.
- Streaming appears buffered:
  - Ensure reverse proxies and hosting preserve SSE streaming semantics.
- Scheduler panel shows stale data:
  - Use Reload button and confirm backend scheduler endpoints are reachable.
- Notifications not appearing:
  - Check /api/notifications/stream connectivity in browser network tab.

## Related Docs

- Root overview: ../README.md
- Backend details: ../backend/README.md
- Architecture deep dive: ../ARCHITECTURE.md
