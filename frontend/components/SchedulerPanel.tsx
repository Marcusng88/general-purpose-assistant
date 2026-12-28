"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { browser, request, complete, removeJob, type Job } from "../portfolio/runtime";
import TaskForm from "./TaskForm";

const BACKEND_URL = "/api";

/* ── Types ── */

type TriggerConfig = {
  cron?: string;
  tz?: string;
  interval_minutes?: number;
  start_hour?: number;
  end_hour?: number;
  run_at?: string;
};

type SchedulerJob = Partial<Omit<Job, "trigger_config">> & {
  id: string;
  name: string;
  type: string;
  trigger_config: string | TriggerConfig;
  prompt: string;
  enabled: number;
  created_at: string;
  updated_at: string;
  next_run_time: string | null;
};

type RunRecord = {
  id: number;
  job_id: string;
  thread_id: string | null;
  started_at: string;
  finished_at: string | null;
  status: "running" | "ok" | "error" | "skipped";
  error: string | null;
  output: string | null;
};

/* ── Helpers ── */

function parseTriggerConfig(raw: string | TriggerConfig): TriggerConfig {
  if (typeof raw === "string") {
    try {
      return JSON.parse(raw);
    } catch {
      return {};
    }
  }
  return raw ?? {};
}

function describeJob(job: SchedulerJob): string {
  const cfg = parseTriggerConfig(job.trigger_config);
  if (job.type === "cron" && cfg.cron) return `cron: ${cfg.cron}`;
  if (job.type === "interval" && cfg.interval_minutes)
    return `every ${cfg.interval_minutes}m`;
  if (job.type === "heartbeat" && cfg.interval_minutes)
    return `every ${cfg.interval_minutes}m`;
  if (job.type === "oneshot" && cfg.run_at) return `once at ${cfg.run_at}`;
  return job.type;
}

function formatTime(iso: string | null): string {
  if (!iso) return "—";
  try {
    return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  } catch {
    return iso;
  }
}

function formatDateTime(iso: string | null): string {
  if (!iso) return "—";
  try {
    const d = new Date(iso);
    return `${d.toLocaleDateString([], { month: "short", day: "numeric" })} ${d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}`;
  } catch {
    return iso;
  }
}

/* ── Status dot ── */

function StatusDot({ running, enabled }: { running: boolean; enabled: number }) {
  if (running) {
    return (
      <span
        className="inline-block w-2 h-2 rounded-full shrink-0"
        style={{ background: "var(--amber, #f59e0b)", boxShadow: "0 0 0 3px rgba(245,158,11,0.25)", animation: "pulse 1.5s infinite" }}
        title="Running"
      />
    );
  }
  if (enabled) {
    return (
      <span
        className="inline-block w-2 h-2 rounded-full shrink-0"
        style={{ background: "var(--teal, #3b9dad)" }}
        title="Enabled"
      />
    );
  }
  return (
    <span
      className="inline-block w-2 h-2 rounded-full shrink-0"
      style={{ background: "var(--text-muted, #6b7280)" }}
      title="Disabled"
    />
  );
}

/* ── Run history row ── */

function RunRow({ run }: { run: RunRecord }) {
  const statusColor =
    run.status === "ok"
      ? "var(--teal)"
      : run.status === "error"
      ? "var(--red, #ef4444)"
      : run.status === "running"
      ? "var(--amber, #f59e0b)"
      : "var(--text-muted)";

  const icon =
    run.status === "ok" ? "✓" : run.status === "error" ? "✕" : run.status === "running" ? "◌" : "–";

  return (
    <div
      className="flex items-start gap-2 px-3 py-1.5 text-xs"
      style={{ borderBottom: "1px solid var(--border)" }}
    >
      <span style={{ color: statusColor, flexShrink: 0, fontWeight: 700 }}>{icon}</span>
      <span style={{ color: "var(--text-secondary)" }}>{formatDateTime(run.started_at)}</span>
      {browser && run.output && <span className="flex-1 whitespace-pre-wrap break-words min-w-0">{run.output}</span>}
      {run.error && (
        <span
          className="flex-1 truncate"
          style={{ color: "var(--red, #ef4444)" }}
          title={run.error}
        >
          — {run.error}
        </span>
      )}
    </div>
  );
}

/* ── Job row ── */

function JobRow({
  job,
  runningJobs,
  onToggle,
  onRunNow,
}: {
  job: SchedulerJob;
  runningJobs: Set<string>;
  onToggle: (id: string, enabled: number) => void;
  onRunNow: (id: string) => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const [runs, setRuns] = useState<RunRecord[]>([]);
  const [loadingRuns, setLoadingRuns] = useState(false);

  const isRunning = browser ? job.status === "Running" : runningJobs.has(job.id);

  const loadRuns = useCallback(async () => {
    setLoadingRuns(true);
    try {
      const r = await request(`${BACKEND_URL}/scheduler/jobs/${job.id}/runs?limit=10`);
      const d = await r.json();
      setRuns(d.runs ?? []);
    } catch {
      /* ignore */
    } finally {
      setLoadingRuns(false);
    }
  }, [job.id]);

  useEffect(() => { if (browser && expanded) void loadRuns(); }, [expanded, job.status, loadRuns]);
  const handleExpand = () => {
    const next = !expanded;
    setExpanded(next);
    if (next) loadRuns();
  };

  const nextTime = job.next_run_time ? `Next: ${formatTime(job.next_run_time)}` : "";

  return (
    <div style={{ borderBottom: "1px solid var(--border)" }}>
      {/* Job summary row */}
      <div
        className="flex items-center gap-2 px-3 py-2.5 cursor-pointer"
        onClick={handleExpand}
        onMouseEnter={(e) => (e.currentTarget.style.background = "var(--surface-hover)")}
        onMouseLeave={(e) => (e.currentTarget.style.background = "transparent")}
      >
        <StatusDot running={isRunning} enabled={job.enabled} />

        <div className="flex flex-col flex-1 min-w-0">
          <span
            className="text-xs font-semibold truncate"
            style={{ color: job.enabled ? "var(--text)" : "var(--text-muted)", fontFamily: "var(--font-display)" }}
          >
            {job.name || job.id}
          </span>
          <span className="text-[11px] truncate" style={{ color: "var(--text-muted)" }}>
            {browser && <>{job.status} · </>}{describeJob(job)}
            {nextTime && <> · {nextTime}</>}
          </span>
        </div>

        {/* Run Now */}
        <button
          title="Run now"
          onClick={(e) => {
            e.stopPropagation();
            onRunNow(job.id);
          }}
          className="w-5 h-5 flex items-center justify-center rounded text-xs shrink-0"
          style={{ color: "var(--text-muted)", border: "1px solid var(--border)" }}
          onMouseEnter={(e) => {
            e.currentTarget.style.color = "var(--teal)";
            e.currentTarget.style.borderColor = "var(--teal)";
          }}
          onMouseLeave={(e) => {
            e.currentTarget.style.color = "var(--text-muted)";
            e.currentTarget.style.borderColor = "var(--border)";
          }}
        >
          ▶
        </button>

        {/* Enable / Disable toggle */}
        <button
          title={job.enabled ? "Disable" : "Enable"}
          onClick={(e) => {
            e.stopPropagation();
            onToggle(job.id, job.enabled);
          }}
          className="text-[10px] px-1.5 py-0.5 rounded shrink-0"
          style={{
            fontFamily: "var(--font-display)",
            letterSpacing: "0.05em",
            background: job.enabled ? "var(--teal-dim, rgba(59,157,173,0.15))" : "var(--surface-elevated)",
            color: job.enabled ? "var(--teal)" : "var(--text-muted)",
            border: `1px solid ${job.enabled ? "rgba(59,157,173,0.4)" : "var(--border)"}`,
          }}
        >
          {job.enabled ? "ON" : "OFF"}
        </button>

        {/* Expand chevron */}
        <span
          className="text-[10px] shrink-0"
          style={{ color: "var(--text-muted)", transform: expanded ? "rotate(180deg)" : "none", transition: "transform 0.2s" }}
        >
          ▼
        </span>
      </div>

      {browser && job.status === "Due" && <button className="btn-ghost" onClick={() => complete(job.id)}>Complete</button>}
      {/* Expanded run history */}
      {expanded && (
        <div
          className="animate-fade-in"
          style={{ background: "var(--surface-elevated)", borderTop: "1px solid var(--border)" }}
        >
          <div
            className="flex items-center justify-between px-3 py-1.5"
            style={{ borderBottom: "1px solid var(--border)" }}
          >
            <span className="text-[10px] uppercase tracking-widest" style={{ color: "var(--text-muted)", fontFamily: "var(--font-display)" }}>
              Run History
            </span>
            <button
              onClick={loadRuns}
              className="text-[10px]"
              style={{ color: "var(--text-muted)" }}
              onMouseEnter={(e) => (e.currentTarget.style.color = "var(--text)")}
              onMouseLeave={(e) => (e.currentTarget.style.color = "var(--text-muted)")}
            >
              ↺
            </button>
          </div>
          {browser && <div className="px-3 py-2 text-xs break-words">
            <p>{job.prompt}</p>
            <TaskForm job={job as Job} />
            <button className="btn-ghost" onClick={() => removeJob(job.id)}>Remove</button>
          </div>}
          {loadingRuns ? (
            <p className="px-3 py-2 text-xs" style={{ color: "var(--text-muted)" }}>Loading…</p>
          ) : runs.length === 0 ? (
            <p className="px-3 py-2 text-xs" style={{ color: "var(--text-muted)" }}>No runs yet.</p>
          ) : (
            runs.map((r) => <RunRow key={r.id} run={r} />)
          )}
        </div>
      )}
    </div>
  );
}

/* ── SchedulerPanel ── */

export default function SchedulerPanel({
  onClose,
  refreshTrigger,
}: {
  onClose: () => void;
  refreshTrigger: number;
}) {
  const [jobs, setJobs] = useState<SchedulerJob[]>([]);
  const [loading, setLoading] = useState(true);
  const [reloading, setReloading] = useState(false);
  const [runningJobs, setRunningJobs] = useState<Set<string>>(new Set());
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const fetchJobs = useCallback(async () => {
    try {
      const r = await request(`${BACKEND_URL}/scheduler/jobs`);
      const d = await r.json();
      setJobs(d.jobs ?? []);
    } catch {
      /* ignore */
    } finally {
      setLoading(false);
    }
  }, []);

  // Initial load + poll every 30s
  useEffect(() => {
    fetchJobs();
    intervalRef.current = setInterval(fetchJobs, 30_000);
    return () => {
      if (intervalRef.current) clearInterval(intervalRef.current);
    };
  }, [fetchJobs]);

  // Re-fetch when an SSE scheduler_update fires
  useEffect(() => {
    if (refreshTrigger > 0) fetchJobs();
  }, [refreshTrigger, fetchJobs]);

  const handleToggle = async (jobId: string, currentEnabled: number) => {
    const nextEnabled = currentEnabled ? 0 : 1;
    try {
      await request(`${BACKEND_URL}/scheduler/jobs/${jobId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled: nextEnabled }),
      });
      fetchJobs();
    } catch {
      /* ignore */
    }
  };

  const handleRunNow = async (jobId: string) => {
    setRunningJobs((prev) => new Set(prev).add(jobId));
    try {
      await request(`${BACKEND_URL}/scheduler/jobs/${jobId}/run`, { method: "POST" });
      // Remove running indicator after a short delay (SSE will update properly)
      setTimeout(() => {
        setRunningJobs((prev) => {
          const next = new Set(prev);
          next.delete(jobId);
          return next;
        });
        fetchJobs();
      }, 3000);
    } catch {
      setRunningJobs((prev) => {
        const next = new Set(prev);
        next.delete(jobId);
        return next;
      });
    }
  };

  const handleReload = async () => {
    setReloading(true);
    try {
      if (browser && !confirm("Enable new AI schedules from Sandbox / cron/schedule.md? They run on this device while the tab is open.")) return;
      await request(`${BACKEND_URL}/scheduler/reload`, { method: "POST" });
      await fetchJobs();
    } catch {
      /* ignore */
    } finally {
      setReloading(false);
    }
  };

  return (
    <aside
      className="w-64 shrink-0 flex flex-col animate-fade-in"
      style={{ borderRight: "1px solid var(--border)", background: "var(--surface)" }}
    >
      {/* Header */}
      <div
        className="flex items-center justify-between px-4 py-3 shrink-0"
        style={{ borderBottom: "1px solid var(--border)" }}
      >
        <span
          className="text-[13px] font-bold uppercase tracking-widest"
          style={{ color: "var(--text-muted)", fontFamily: "var(--font-display)" }}
        >
          Scheduler
        </span>
        <div className="flex items-center gap-2">
          <button
            onClick={handleReload}
            disabled={reloading}
            title="Reload from schedule.md"
            className="text-xs px-2 py-0.5 rounded"
            style={{
              color: "var(--text-muted)",
              border: "1px solid var(--border)",
              opacity: reloading ? 0.5 : 1,
            }}
            onMouseEnter={(e) => (e.currentTarget.style.color = "var(--text)")}
            onMouseLeave={(e) => (e.currentTarget.style.color = "var(--text-muted)")}
          >
            {reloading ? "…" : "Reload"}
          </button>
          <button
            onClick={onClose}
            className="text-sm leading-none transition-colors w-5 h-5 flex items-center justify-center rounded"
            style={{ color: "var(--text-muted)" }}
            onMouseEnter={(e) => (e.currentTarget.style.color = "var(--text)")}
            onMouseLeave={(e) => (e.currentTarget.style.color = "var(--text-muted)")}
          >
            ✕
          </button>
        </div>
      </div>

      {browser && <div className="p-3 text-xs" style={{color:"var(--text-secondary)"}}>
        <TaskForm /> Keep this tab open. Missed tasks run on return. Switch off to cancel.
      </div>}
      {/* Job list */}
      <div className="flex-1 overflow-y-auto">
        {loading ? (
          <p className="px-4 py-3 text-xs" style={{ color: "var(--text-muted)" }}>
            Loading…
          </p>
        ) : jobs.length === 0 ? (
          <p className="px-4 py-3 text-xs" style={{ color: "var(--text-muted)" }}>
            No scheduled jobs.
          </p>
        ) : (
          jobs.map((job) => (
            <JobRow
              key={job.id}
              job={job}
              runningJobs={runningJobs}
              onToggle={handleToggle}
              onRunNow={handleRunNow}
            />
          ))
        )}
      </div>
    </aside>
  );
}
