"use client";

import { useState, useEffect, useRef } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Prism as SyntaxHighlighter } from "react-syntax-highlighter";
import { okaidia } from "react-syntax-highlighter/dist/esm/styles/prism";

/* ── Types ──────────────────────────────────────────────────── */

export type ToolCall = {
  name: string;
  tool_call_id: string;
  args?: Record<string, unknown>;
  result?: string;
  state: "pending" | "running" | "completed" | "error";
};

export type Step = {
  id: string;
  agent: string;
  content: string;
  status: "running" | "completed" | "error";
  startedAt: number;
  completedAt?: number;
};

export type Interrupt = {
  tool?: string;
  args?: Record<string, unknown>;
  description?: string;
};

export type Artifact = {
  id: string;
  artifact_type: "html" | "svg";
  title?: string;
  content: string;
  /** True while artifact body is still streaming in */
  isStreaming?: boolean;
};

export type Message = {
  id: string;
  role: "user" | "assistant";
  content: string;
  /** Reasoning / thinking tokens streamed before the answer */
  reasoning?: string;
  /** Whether reasoning is still streaming */
  isReasoning?: boolean;
  toolCalls?: ToolCall[];
  steps?: Step[];
  structuredOutput?: unknown;
  interrupt?: Interrupt;
  artifacts?: Artifact[];
  checkpointId?: string;
  isStreaming?: boolean;
};

type Props = {
  message: Message;
  onEdit?: (content: string) => void;
  onRegenerate?: () => void;
  onInterruptDecision?: (decision: { type: string; reason?: string }) => void;
};

/* ── Main component ─────────────────────────────────────────── */

export default function MessageBubble({
  message,
  onEdit,
  onRegenerate,
  onInterruptDecision,
}: Props) {
  const isUser = message.role === "user";

  return (
    <div
      className={`flex gap-3 px-4 py-3 group ${isUser ? "flex-row-reverse" : "flex-row"}`}
    >
      {/* Avatar */}
      <div
        className={`flex-shrink-0 w-7 h-7 rounded-full flex items-center justify-center text-[13px] font-bold mt-0.5 tracking-widest ${
          isUser
            ? "bg-[var(--accent)] text-[#07080B]"
            : "border border-[var(--border-bright)] bg-[var(--surface-elevated)] text-[var(--text-secondary)]"
        }`}
        style={{ fontFamily: "var(--font-display)" }}
      >
        {isUser ? "U" : "N"}
      </div>

      {/* Content column */}
      <div className={`flex flex-col gap-1.5 min-w-0 ${isUser ? "items-end flex-1" : "flex-1"}`}>

        {/* ── Reasoning / Thinking panel ── */}
        {(message.reasoning || message.isReasoning) && (
          <ThinkingPanel content={message.reasoning} isStreaming={!!message.isReasoning} />
        )}

        {/* ── Subagent steps ── */}
        {message.steps && message.steps.length > 0 && (
          <div className="w-full space-y-1.5">
            <SubagentProgress steps={message.steps} />
            {message.steps.map((step) => (
              <SubagentCard key={step.id} step={step} />
            ))}
            {message.steps.every((s) => s.status === "completed") &&
              !!message.isStreaming &&
              !message.content && (
                <SynthesisIndicator count={message.steps.length} />
              )}
          </div>
        )}

        {/* ── Tool calls ── */}
        {message.toolCalls && message.toolCalls.length > 0 && (
          <div className="w-full space-y-1.5">
            {message.toolCalls.map((tc) => (
              <ToolCallItem key={tc.tool_call_id} toolCall={tc} />
            ))}
          </div>
        )}

        {/* ── HITL Interrupt card ── */}
        {message.interrupt && onInterruptDecision && (
          <InterruptCard interrupt={message.interrupt} onDecision={onInterruptDecision} />
        )}

        {/* ── Main message bubble ── */}
        {(message.content || (message.isStreaming && !message.interrupt)) && (
          <div
            className={`leading-relaxed ${
              isUser
                ? "rounded-2xl rounded-tr-sm px-4 py-3 max-w-[88%] text-[var(--text)]"
                : "w-full rounded-2xl rounded-tl-sm px-4 py-3"
            }`}
            style={
              isUser
                ? {
                    fontSize: "15px",
                    background: "var(--surface-elevated)",
                    border: "1px solid var(--border-bright)",
                  }
                : {
                    fontSize: "15px",
                    background: "var(--surface)",
                    border: "1px solid var(--border)",
                  }
            }
          >
            {isUser ? (
              <span className="whitespace-pre-wrap break-words" style={{ color: "var(--text)" }}>
                {message.content}
              </span>
            ) : (
              <div className="prose">
                <ReactMarkdown
                  disallowedElements={process.env.NEXT_PUBLIC_PORTFOLIO === "1" ? ["img", "a"] : undefined}
                  unwrapDisallowed
                  remarkPlugins={[remarkGfm]}
                  components={{
                    code({ className, children, ...props }) {
                      const isBlock = !!className?.startsWith("language-");
                      if (isBlock) {
                        return (
                          <CodeBlock language={className?.replace("language-", "") ?? ""}>
                            {String(children).replace(/\n$/, "")}
                          </CodeBlock>
                        );
                      }
                      return <code className={className} {...props}>{children}</code>;
                    },
                    a({ children, href }) {
                      return (
                        <a href={href} target="_blank" rel="noopener noreferrer">
                          {children}
                        </a>
                      );
                    },
                  }}
                >
                  {message.content}
                </ReactMarkdown>
                {/* Streaming cursor */}
                {message.isStreaming && message.content && (
                  <span
                    className="inline-block w-1.5 h-[1em] ml-0.5 rounded-sm align-middle animate-pulse-amber"
                    style={{ background: "var(--accent)" }}
                  />
                )}
              </div>
            )}

            {/* Empty streaming dots */}
            {message.isStreaming && !message.content && (
              <div className="flex gap-1 items-center py-0.5">
                <span
                  className="w-1.5 h-1.5 rounded-full animate-bounce [animation-delay:0ms]"
                  style={{ background: "var(--accent)" }}
                />
                <span
                  className="w-1.5 h-1.5 rounded-full animate-bounce [animation-delay:150ms]"
                  style={{ background: "var(--accent)" }}
                />
                <span
                  className="w-1.5 h-1.5 rounded-full animate-bounce [animation-delay:300ms]"
                  style={{ background: "var(--accent)" }}
                />
              </div>
            )}
          </div>
        )}

        {/* ── Artifact cards ── */}
        {message.artifacts && message.artifacts.length > 0 && (
          <div className="w-full space-y-2">
            {message.artifacts.map((artifact) => (
              <ArtifactCard key={artifact.id} artifact={artifact} />
            ))}
          </div>
        )}

        {/* ── Structured output card ── */}
        {message.structuredOutput !== undefined && (
          <StructuredOutputCard data={message.structuredOutput} />
        )}

        {/* ── Branch controls (edit / regenerate) ── */}
        {!message.isStreaming && (onEdit || onRegenerate) && (
          <div className="flex items-center gap-3 opacity-0 group-hover:opacity-100 transition-opacity duration-200">
            {isUser && onEdit && (
              <button
                onClick={() => onEdit(message.content)}
                className="text-[13px] flex items-center gap-1 transition-colors"
                style={{ color: "var(--text-muted)", fontFamily: "var(--font-display)" }}
                onMouseEnter={e => (e.currentTarget.style.color = "var(--text-secondary)")}
                onMouseLeave={e => (e.currentTarget.style.color = "var(--text-muted)")}
              >
                ✎ Edit
              </button>
            )}
            {!isUser && onRegenerate && (
              <button
                onClick={onRegenerate}
                className="text-[13px] flex items-center gap-1 transition-colors"
                style={{ color: "var(--text-muted)", fontFamily: "var(--font-display)" }}
                onMouseEnter={e => (e.currentTarget.style.color = "var(--text-secondary)")}
                onMouseLeave={e => (e.currentTarget.style.color = "var(--text-muted)")}
              >
                ↺ Regenerate
              </button>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

/* ── Reasoning / Thinking panel ─────────────────────────────── */

function ThinkingPanel({ content, isStreaming }: { content?: string; isStreaming: boolean }) {
  const [open, setOpen] = useState(isStreaming);

  return (
    <div className="w-full">
      <button
        onClick={() => setOpen((o) => !o)}
        className="flex items-center gap-1.5 text-xs mb-1 transition-colors"
        style={{ color: "var(--yellow)", fontFamily: "var(--font-display)" }}
        onMouseEnter={e => (e.currentTarget.style.opacity = "1")}
        onMouseLeave={e => (e.currentTarget.style.opacity = "0.8")}
      >
        <span className={`transition-transform duration-150 text-[8px] ${open ? "rotate-90" : ""}`}>▶</span>
        <span className="font-semibold tracking-wide">Thinking</span>
        {isStreaming && (
          <span
            className="w-1.5 h-1.5 rounded-full ml-0.5 animate-pulse-amber"
            style={{ background: "var(--yellow)" }}
          />
        )}
      </button>
      {open && (
        <div
          className="ml-3 pl-3 rounded-r-lg p-2.5 leading-relaxed whitespace-pre-wrap break-words"
          style={{
            fontSize: "13px",
            borderLeft: "2px solid rgba(200, 152, 48, 0.3)",
            background: "var(--yellow-dim)",
            color: "rgba(220, 226, 240, 0.55)",
            fontFamily: "var(--font-mono)",
          }}
        >
          {content}
          {isStreaming && (
            <span
              className="inline-block w-1 h-3 ml-0.5 rounded-sm align-middle animate-pulse-amber"
              style={{ background: "var(--yellow)" }}
            />
          )}
        </div>
      )}
    </div>
  );
}

/* ── Helpers ────────────────────────────────────────────────── */

function formatAgentName(name: string): string {
  return name.split("_").map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(" ");
}

function getElapsed(startedAt: number, completedAt?: number): string {
  const ms = (completedAt ?? Date.now()) - startedAt;
  const s = Math.round(ms / 1000);
  if (s < 60) return `${s}s`;
  return `${Math.floor(s / 60)}m ${s % 60}s`;
}

/* ── Subagent progress bar ───────────────────────────────────── */

function SubagentProgress({ steps }: { steps: Step[] }) {
  const completed = steps.filter((s) => s.status === "completed").length;
  const total = steps.length;
  const pct = total > 0 ? Math.round((completed / total) * 100) : 0;

  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between text-[13px]" style={{ color: "var(--text-muted)" }}>
        <span style={{ fontFamily: "var(--font-display)", letterSpacing: "0.06em", fontSize: "13px", textTransform: "uppercase" }}>
          Subagents
        </span>
        <span>{completed}/{total} complete</span>
      </div>
      <div className="h-0.5 rounded-full overflow-hidden" style={{ background: "var(--border-bright)" }}>
        <div
          className="h-full rounded-full transition-all duration-500"
          style={{ width: `${pct}%`, background: "var(--accent)" }}
        />
      </div>
    </div>
  );
}

/* ── Subagent card ───────────────────────────────────────────── */

function SubagentCard({ step }: { step: Step }) {
  const [expanded, setExpanded] = useState(step.status === "running");

  const statusStyle = {
    running: { color: "var(--yellow)" },
    completed: { color: "var(--green)" },
    error: { color: "var(--red)" },
  };

  const statusIcons = {
    running: (
      <span
        className="inline-block w-3 h-3 rounded-full border-2"
        style={{
          borderColor: "rgba(200,152,48,0.3)",
          borderTopColor: "var(--yellow)",
          animation: "spinSlow 0.8s linear infinite",
        }}
      />
    ),
    completed: <span style={{ color: "var(--green)" }}>✓</span>,
    error: <span style={{ color: "var(--red)" }}>✕</span>,
  };

  const elapsed = step.status === "completed" ? getElapsed(step.startedAt, step.completedAt) : null;

  return (
    <div
      className="w-full rounded-xl overflow-hidden text-xs"
      style={{ background: "var(--surface)", border: "1px solid var(--border)" }}
    >
      <button
        onClick={() => setExpanded((e) => !e)}
        className="w-full flex items-center gap-2 px-3 py-2 text-left transition-colors"
        style={{ fontFamily: "var(--font-body)" }}
        onMouseEnter={e => (e.currentTarget.style.background = "var(--surface-hover)")}
        onMouseLeave={e => (e.currentTarget.style.background = "transparent")}
      >
        <span className="flex-shrink-0">{statusIcons[step.status]}</span>
        <span className="font-medium flex-1" style={{ color: "var(--text)" }}>
          {formatAgentName(step.agent)}
        </span>
        {elapsed && (
          <span style={{ color: "var(--text-muted)", fontSize: "13px" }}>{elapsed}</span>
        )}
        <span className="text-[13px] capitalize" style={statusStyle[step.status]}>{step.status}</span>
        <span
          className={`text-[13px] transition-transform duration-150 ${expanded ? "rotate-90" : ""}`}
          style={{ color: "var(--text-muted)" }}
        >
          ▶
        </span>
      </button>

      {expanded && (
        <div
          className="px-3 py-2.5 text-[13px] whitespace-pre-wrap break-words leading-relaxed max-h-40 overflow-y-auto"
          style={{
            borderTop: "1px solid var(--border)",
            color: "var(--text-secondary)",
            fontFamily: "var(--font-mono)",
          }}
        >
          {step.content ? (
            <>
              {step.content}
              {step.status === "running" && (
                <span
                  className="inline-block w-1 h-3 ml-0.5 rounded-sm align-middle animate-pulse-amber"
                  style={{ background: "var(--text-muted)" }}
                />
              )}
            </>
          ) : (
            <span style={{ color: "var(--text-muted)" }} className="animate-pulse">Working…</span>
          )}
        </div>
      )}
    </div>
  );
}

/* ── Synthesis indicator ─────────────────────────────────────── */

function SynthesisIndicator({ count }: { count: number }) {
  return (
    <div
      className="flex items-center gap-2 rounded-lg px-3 py-2 text-xs"
      style={{
        background: "var(--accent-glow)",
        border: "1px solid rgba(232, 151, 58, 0.2)",
        color: "rgba(232, 151, 58, 0.7)",
        fontFamily: "var(--font-body)",
      }}
    >
      <span
        className="inline-block w-3 h-3 rounded-full border-2 flex-shrink-0"
        style={{
          borderColor: "rgba(232,151,58,0.25)",
          borderTopColor: "var(--accent)",
          animation: "spinSlow 0.8s linear infinite",
        }}
      />
      Synthesizing results from {count} subagent{count !== 1 ? "s" : ""}…
    </div>
  );
}

/* ── Tool call item ──────────────────────────────────────────── */

function ToolCallItem({ toolCall }: { toolCall: ToolCall }) {
  const statusStyles = {
    pending: { color: "var(--text-muted)" },
    running: { color: "var(--yellow)" },
    completed: { color: "var(--green)" },
    error: { color: "var(--red)" },
  };
  const icons = { pending: "○", running: "⟳", completed: "✓", error: "✕" };

  return (
    <div
      className="w-full rounded-xl overflow-hidden text-xs"
      style={{ background: "var(--surface)", border: "1px solid var(--border)" }}
    >
      <div className="flex items-center gap-2 px-3 py-2">
        <span
          className={toolCall.state === "running" ? "animate-spin" : ""}
          style={statusStyles[toolCall.state]}
        >
          {icons[toolCall.state]}
        </span>
        <span className="font-medium" style={{ color: "var(--text)", fontFamily: "var(--font-mono)" }}>
          {toolCall.name}
        </span>
        <span className="ml-auto text-[13px] capitalize" style={statusStyles[toolCall.state]}>
          {toolCall.state}
        </span>
      </div>

      {toolCall.args && Object.keys(toolCall.args).length > 0 && (
        <details className="group/args" style={{ borderTop: "1px solid var(--border)" }}>
          <summary
            className="cursor-pointer list-none px-3 py-1.5 flex items-center gap-1.5 transition-colors"
            style={{ color: "var(--text-muted)", fontFamily: "var(--font-body)" }}
          >
            <span className="group-open/args:rotate-90 transition-transform inline-block text-[9px]">▶</span>
            <span>Input</span>
          </summary>
          <div className="px-3 pb-2.5">
            <pre
              className="text-[13px] overflow-x-auto leading-relaxed"
              style={{ color: "var(--text-secondary)", fontFamily: "var(--font-mono)" }}
            >
              {JSON.stringify(toolCall.args, null, 2)}
            </pre>
          </div>
        </details>
      )}

      {toolCall.result && (
        <div style={{ borderTop: "1px solid var(--border)" }} className="px-3 py-2">
          <div
            className="text-[13px] uppercase tracking-wider mb-1"
            style={{ color: "var(--text-muted)", fontFamily: "var(--font-display)" }}
          >
            Output
          </div>
          <div
            className="text-[13px] whitespace-pre-wrap max-h-28 overflow-y-auto leading-relaxed"
            style={{ color: "var(--text-secondary)", fontFamily: "var(--font-mono)" }}
          >
            {toolCall.result}
          </div>
        </div>
      )}
    </div>
  );
}

/* ── HITL Interrupt card ─────────────────────────────────────── */

function InterruptCard({
  interrupt,
  onDecision,
}: {
  interrupt: Interrupt;
  onDecision: (d: { type: string; reason?: string }) => void;
}) {
  return (
    <div
      className="w-full rounded-xl p-3.5"
      style={{
        border: "1px solid rgba(200, 152, 48, 0.35)",
        background: "var(--yellow-dim)",
      }}
    >
      <div className="flex items-center gap-2 mb-2.5">
        <span style={{ color: "var(--yellow)", fontSize: "15px" }}>◈</span>
        <span
          className="font-semibold text-xs tracking-wide"
          style={{ color: "rgba(220,226,240,0.9)", fontFamily: "var(--font-display)" }}
        >
          Approval Required
        </span>
      </div>

      {interrupt.tool && (
        <div className="text-xs mb-1" style={{ color: "var(--text-secondary)" }}>
          Tool:{" "}
          <span style={{ color: "var(--text)", fontFamily: "var(--font-mono)" }}>{interrupt.tool}</span>
        </div>
      )}

      {interrupt.description && (
        <p className="text-xs mb-3 leading-relaxed" style={{ color: "var(--text-secondary)" }}>
          {interrupt.description}
        </p>
      )}

      {interrupt.args && Object.keys(interrupt.args).length > 0 && (
        <div
          className="mb-3 p-2.5 rounded-lg"
          style={{ background: "var(--surface)", border: "1px solid var(--border)" }}
        >
          <pre
            className="text-[13px] overflow-x-auto leading-relaxed"
            style={{ color: "var(--text-secondary)", fontFamily: "var(--font-mono)" }}
          >
            {JSON.stringify(interrupt.args, null, 2)}
          </pre>
        </div>
      )}

      <div className="flex gap-2">
        <button
          onClick={() => onDecision({ type: "approve" })}
          className="flex-1 text-xs py-1.5 px-3 rounded-lg transition-colors"
          style={{
            background: "var(--green-dim)",
            border: "1px solid rgba(64, 168, 112, 0.3)",
            color: "rgba(64, 200, 130, 0.9)",
            fontFamily: "var(--font-display)",
          }}
          onMouseEnter={e => (e.currentTarget.style.background = "rgba(64,168,112,0.2)")}
          onMouseLeave={e => (e.currentTarget.style.background = "var(--green-dim)")}
        >
          ✓ Approve
        </button>
        <button
          onClick={() => onDecision({ type: "reject", reason: "User rejected" })}
          className="flex-1 text-xs py-1.5 px-3 rounded-lg transition-colors"
          style={{
            background: "var(--red-dim)",
            border: "1px solid rgba(192, 90, 72, 0.3)",
            color: "rgba(220, 120, 100, 0.9)",
            fontFamily: "var(--font-display)",
          }}
          onMouseEnter={e => (e.currentTarget.style.background = "rgba(192,90,72,0.2)")}
          onMouseLeave={e => (e.currentTarget.style.background = "var(--red-dim)")}
        >
          ✕ Reject
        </button>
      </div>
    </div>
  );
}

/* ── Structured output card ──────────────────────────────────── */

function StructuredOutputCard({ data }: { data: unknown }) {
  const [expanded, setExpanded] = useState(true);

  return (
    <div
      className="w-full rounded-xl overflow-hidden text-xs"
      style={{ border: "1px solid rgba(59,157,173,0.3)", background: "var(--teal-dim)" }}
    >
      <button
        onClick={() => setExpanded((e) => !e)}
        className="w-full flex items-center gap-2 px-3 py-2 text-left transition-colors"
        style={{ borderBottom: expanded ? "1px solid rgba(59,157,173,0.2)" : "none" }}
        onMouseEnter={e => (e.currentTarget.style.background = "rgba(59,157,173,0.05)")}
        onMouseLeave={e => (e.currentTarget.style.background = "transparent")}
      >
        <span style={{ color: "var(--teal)" }}>◈</span>
        <span
          className="font-semibold"
          style={{ color: "rgba(220,226,240,0.85)", fontFamily: "var(--font-display)", letterSpacing: "0.04em" }}
        >
          Structured Output
        </span>
        <span className={`ml-auto transition-transform ${expanded ? "rotate-90" : ""}`} style={{ color: "var(--teal)" }}>
          ▶
        </span>
      </button>
      {expanded && (
        <div className="p-3">
          <pre
            className="overflow-x-auto text-[13px] leading-relaxed"
            style={{ color: "rgba(220,226,240,0.65)", fontFamily: "var(--font-mono)" }}
          >
            {JSON.stringify(data, null, 2)}
          </pre>
        </div>
      )}
    </div>
  );
}

/* ── Artifact card ───────────────────────────────────────────── */

function ArtifactCard({ artifact }: { artifact: Artifact }) {
  const [viewSource, setViewSource] = useState(false);
  const [copied, setCopied] = useState(false);
  const sourceRef = useRef<HTMLPreElement>(null);
  const isStreaming = !!artifact.isStreaming;
  const isSvg = artifact.artifact_type === "svg";

  useEffect(() => {
    if (isStreaming && sourceRef.current) {
      sourceRef.current.scrollTop = sourceRef.current.scrollHeight;
    }
  }, [artifact.content, isStreaming]);

  const handleCopy = () => {
    navigator.clipboard.writeText(artifact.content).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    });
  };

  return (
    <div
      className="w-full rounded-xl overflow-hidden"
      style={{ border: "1px solid var(--border-bright)" }}
    >
      {/* Header */}
      <div
        className="flex items-center gap-2 px-3 py-2"
        style={{ background: "var(--surface-elevated)", borderBottom: "1px solid var(--border)" }}
      >
        <span
          className="text-[9px] font-bold px-2 py-0.5 rounded uppercase tracking-widest shrink-0"
          style={{
            background: "var(--accent-dim)",
            color: "var(--accent)",
            border: "1px solid rgba(232,151,58,0.2)",
            fontFamily: "var(--font-display)",
          }}
        >
          {artifact.artifact_type}
        </span>
        <span
          className="text-xs flex-1 truncate font-medium"
          style={{ color: "var(--text)", fontFamily: "var(--font-body)" }}
        >
          {artifact.title || "Artifact"}
        </span>
        {isStreaming ? (
          <span
            className="flex items-center gap-1.5 text-[13px] shrink-0"
            style={{ color: "rgba(232,151,58,0.6)" }}
          >
            <span
              className="w-1.5 h-1.5 rounded-full animate-pulse-amber"
              style={{ background: "var(--accent)" }}
            />
            Generating…
          </span>
        ) : (
          <>
            <button
              onClick={handleCopy}
              className="text-[13px] transition-colors shrink-0"
              style={{ color: copied ? "var(--green)" : "var(--text-muted)", fontFamily: "var(--font-display)" }}
            >
              {copied ? "✓ Copied" : "Copy"}
            </button>
            <button
              onClick={() => setViewSource((v) => !v)}
              className="text-[13px] transition-colors shrink-0"
              style={{
                color: viewSource ? "var(--accent)" : "var(--text-muted)",
                fontFamily: "var(--font-display)",
              }}
            >
              {viewSource ? "Preview" : "Source"}
            </button>
          </>
        )}
      </div>

      {/* Content */}
      {isStreaming ? (
        <div className="relative" style={{ background: "var(--bg)" }}>
          <pre
            ref={sourceRef}
            className="p-3 text-[13px] whitespace-pre-wrap break-words leading-relaxed max-h-52 overflow-y-auto"
            style={{ color: "var(--text-muted)", fontFamily: "var(--font-mono)" }}
          >
            {artifact.content}
            <span
              className="inline-block w-1 h-3 ml-0.5 rounded-sm align-middle animate-pulse-amber"
              style={{ background: "var(--accent)" }}
            />
          </pre>
          <div
            className="absolute bottom-0 left-0 right-0 h-6 pointer-events-none"
            style={{ background: "linear-gradient(to top, var(--bg), transparent)" }}
          />
        </div>
      ) : viewSource ? (
        <div className="max-h-80 overflow-y-auto" style={{ background: "var(--bg)" }}>
          <pre
            className="p-3 text-[13px] whitespace-pre-wrap break-words leading-relaxed"
            style={{ color: "var(--text-secondary)", fontFamily: "var(--font-mono)" }}
          >
            {artifact.content}
          </pre>
        </div>
      ) : isSvg ? (
        <div
          className="p-4 flex items-center justify-center min-h-[180px] overflow-auto"
          style={{ background: "var(--surface)" }}
          dangerouslySetInnerHTML={{ __html: artifact.content }}
        />
      ) : (
        <iframe
          srcDoc={artifact.content}
          className="w-full border-0 block"
          style={{ height: "450px" }}
          sandbox="allow-scripts allow-forms allow-pointer-lock"
          title={artifact.title || "HTML Artifact"}
        />
      )}
    </div>
  );
}

/* ── Code block with copy button ────────────────────────────── */

function CodeBlock({ language, children }: { language: string; children: string }) {
  const [copied, setCopied] = useState(false);

  const handleCopy = () => {
    navigator.clipboard.writeText(children).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    });
  };

  return (
    <div
      className="my-2 rounded-lg overflow-hidden"
      style={{ border: "1px solid var(--border-bright)" }}
    >
      {/* Language bar */}
      <div
        className="flex items-center justify-between px-3 py-1.5"
        style={{
          background: "var(--surface-elevated)",
          borderBottom: "1px solid var(--border)",
        }}
      >
        <span
          className="text-[13px] uppercase tracking-widest"
          style={{ color: "var(--text-muted)", fontFamily: "var(--font-display)" }}
        >
          {language || "code"}
        </span>
        <button
          onClick={handleCopy}
          className="text-[13px] transition-colors"
          style={{ color: copied ? "var(--green)" : "var(--text-muted)", fontFamily: "var(--font-display)" }}
        >
          {copied ? "✓ Copied" : "Copy"}
        </button>
      </div>
      {/* Code */}
      <SyntaxHighlighter
        language={language || "text"}
        style={okaidia}
        customStyle={{
          margin: 0,
          borderRadius: "0 0 0.5rem 0.5rem",
          border: "none",
          fontSize: "0.8125rem",
          lineHeight: "1.65",
          padding: "1rem 1.25rem",
        }}
        codeTagProps={{ style: { fontFamily: "var(--font-mono)" } }}
        wrapLongLines={false}
      >
        {children}
      </SyntaxHighlighter>
    </div>
  );
}
