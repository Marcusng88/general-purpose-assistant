---
name: nextjs-best-practices
description: Best practices for building Next.js applications (App Router, Server Components, performance, data fetching, deployment)
---

# Next.js Best Practices Skill

## When to Use
Any task involving Next.js: scaffolding, routing, data fetching, components, performance, API routes, or deployment.

## Core Principles

### 1. App Router (Next.js 13+)
- Default to the App Router (`app/`) over Pages Router
- Use Server Components by default — only add `"use client"` when you need:
  - Browser APIs (window, document, localStorage)
  - Event handlers (onClick, onChange)
  - React hooks (useState, useEffect, useContext)
- Keep Client Components as leaf nodes — push `"use client"` as far down the tree as possible

### 2. Data Fetching
- Fetch data in Server Components using `async/await` directly — no useEffect for data loading
- Use `fetch()` with Next.js cache options:
  - `{ cache: 'force-cache' }` — static (default)
  - `{ cache: 'no-store' }` — dynamic, always fresh
  - `{ next: { revalidate: 60 } }` — ISR, revalidate every N seconds
- Avoid waterfalls: fetch in parallel with `Promise.all` when data is independent
- Use React `cache()` to deduplicate requests across a render

### 3. Routing & Layouts
- Use nested layouts (`layout.tsx`) to share UI without re-rendering on navigation
- Use `loading.tsx` for automatic Suspense boundaries
- Use `error.tsx` for granular error boundaries per route segment
- Use Route Groups `(group)` to organize without affecting URL structure
- Dynamic routes: `[slug]`, catch-all: `[...slug]`, optional: `[[...slug]]`

### 4. Performance
- Use `next/image` (`<Image>`) for all images — never raw `<img>` for local/remote assets
- Use `next/font` to self-host fonts — eliminates layout shift and external requests
- Use `next/link` (`<Link>`) for all internal navigation
- Enable `Partial Prerendering` (PPR) for hybrid static/dynamic pages where applicable
- Avoid large Client Component bundles — use dynamic imports (`next/dynamic`) with `ssr: false` for heavy client-only libs

### 5. API Routes & Server Actions
- Prefer **Server Actions** (`"use server"`) over API routes for form mutations and simple data writes
- Use API Routes (`app/api/route.ts`) for webhooks, third-party callbacks, or public REST endpoints
- Always validate and sanitize input in Server Actions and API routes
- Return proper HTTP status codes from Route Handlers

### 6. State Management
- Use URL state (`useSearchParams`, `useRouter`) for shareable/bookmarkable UI state
- Use React Context only for truly global UI state (theme, auth) — keep it in a Client Component provider
- Avoid global client state for data that can be fetched server-side

### 7. TypeScript
- Enable strict mode in `tsconfig.json`
- Type page props with the generated `PageProps` pattern: `{ params, searchParams }`
- Type Server Action arguments and return values explicitly

### 8. Security
- Never expose secrets in Client Components or `NEXT_PUBLIC_` env vars
- Validate all user input server-side even with client-side validation
- Use `next/headers` cookies/headers only in Server Components or Route Handlers
- Set appropriate Content Security Policy headers in `next.config.js`

## Instructions
1. Always ask which Next.js version and router (App/Pages) if not obvious
2. Default to App Router patterns for any new code
3. Call out any anti-patterns (client fetching, raw img tags, missing error boundaries)
4. Provide runnable code snippets, not pseudocode
