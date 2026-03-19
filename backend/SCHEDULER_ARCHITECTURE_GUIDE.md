# Scheduler and Heartbeat Architecture Guide

## Purpose

This guide explains:
1. What is most important right now.
2. How each architecture part works.
3. A practical rollout order.

This is design guidance only. No implementation details yet.

## Executive Priority (What matters most)

1. Runtime scheduler control plane (highest priority)
- Why: If jobs are only written to a file but not synchronized to the running scheduler, automation appears broken.
- Outcome: New jobs become active immediately and predictably.

2. Correct schedule types (very high priority)
- Why: One-shot jobs and recurring jobs are different.
- Outcome: "Run in 2 minutes" works correctly with a one-shot trigger instead of drifting to the next day.

3. Reliability and visibility (high priority)
- Why: Silent failures are the hardest failures.
- Outcome: You can see job status, missed runs, and errors quickly.

4. Queue lanes and concurrency controls (medium-high priority)
- Why: Background automation can degrade user chat responsiveness.
- Outcome: User chat stays responsive while heartbeat and cron run safely.

5. Advanced policy and security controls (important but after core stability)
- Why: Scheduler write surfaces are sensitive.
- Outcome: Reduced risk of unsafe or abusive job creation.

## Core Architecture Components

### 1) Control Plane

Role:
- Own scheduling operations: add, remove, reload, run-now, list.
- Keep runtime scheduler state authoritative.

How it works:
- API calls modify runtime scheduler state first.
- Declarative files are imported through explicit sync/reload actions.

Why it is critical:
- Prevents mismatch between "job exists in file" and "job exists in scheduler".

### 2) Runtime Plane

Role:
- Execute scheduled jobs.

How it works:
- One-shot jobs use absolute datetime triggers.
- Recurring jobs use cron triggers.
- Optional interval jobs use interval triggers.

Why it is critical:
- Correct trigger type determines whether jobs run at the intended time.

### 3) State Plane

Role:
- Persist jobs and run outcomes.

How it works:
- Store job definitions in durable storage.
- Store run history with status and errors.
- Rebuild runtime jobs from storage on restart.

Why it is important:
- Restarts do not lose automation behavior.

### 4) Config Plane

Role:
- Human-editable source for operational intent.

How it works:
- Keep schedule markdown as documentation and import source.
- Use explicit reconcile/reload to apply edits.

Why it is important:
- Human-friendly editing remains possible without sacrificing runtime correctness.

### 5) Queue Plane

Role:
- Protect responsiveness and consistency under concurrency.

How it works:
- Separate execution lanes: user chat, heartbeat, cron.
- Per-lane concurrency limits.
- Optional per-session serialization.

Why it is important:
- Prevents background jobs from starving user interactions.

### 6) Observability Plane

Role:
- Make scheduler behavior visible and diagnosable.

How it works:
- Expose job inventory and next run times.
- Record run status, duration, and errors.
- Emit correlation ids across request, schedule, and agent run.

Why it is important:
- Faster troubleshooting and safer operations.

### 7) Security and Policy Plane

Role:
- Restrict who can create or mutate persistent automation.

How it works:
- Stronger authz for scheduler write actions.
- Guardrails on frequency, target scope, and allowed job classes.

Why it is important:
- Prevents accidental or malicious persistence abuse.

## Why Gateway Pattern matters for your project

Gateway pattern means one central service owns automation decisions and runtime truth.

Benefits:
1. Single source of truth for scheduling state.
2. Clear operational workflow for reload and run-now actions.
3. Lower risk of hidden side effects from file-only edits.

## Why Queue Lanes matter for your project

Queue lanes separate interactive and background workloads.

Benefits:
1. User chat latency stays stable.
2. Heartbeat and cron do not block each other unexpectedly.
3. Predictable behavior under load spikes.

## Practical Rollout Plan

### Phase 1: Stability First

Goals:
1. Runtime control operations (reload/list/add/remove/run-now).
2. Correct one-shot versus recurring scheduling behavior.

Success criteria:
1. New jobs become active without restart.
2. One-shot jobs fire exactly once at expected time.

### Phase 2: Reliability and Persistence

Goals:
1. Durable job storage.
2. Run history and failure visibility.
3. Misfire handling policies.

Success criteria:
1. Restart does not lose jobs.
2. Failed and skipped runs are visible.

### Phase 3: Scale and Governance

Goals:
1. Lane-based concurrency controls.
2. Fine-grained authorization and policy limits.

Success criteria:
1. User chat remains responsive during heavy automation.
2. Scheduler write actions are controlled and auditable.

## Decision Summary

If only one thing is done now:
1. Build the runtime scheduler control plane.

If two things are done now:
1. Runtime control plane.
2. Correct one-shot scheduling type.

If three things are done now:
1. Runtime control plane.
2. Correct one-shot scheduling type.
3. Observability for run status and failures.
