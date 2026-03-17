"use client";

import { useState, useEffect, useRef } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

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
  /** Called when user clicks "Edit" on a human message */
  onEdit?: (content: string) => void;
  /** Called when user clicks "Regenerate" on an AI message */
  onRegenerate?: () => void;
  /** Called when user approves / rejects a HITL interrupt */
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
      className={`flex gap-3 px-4 py-3 group ${
        isUser ? "flex-row-reverse" : "flex-row"
      }`}
    >
      {/* Avatar */}
      <div
        className={`flex-shrink-0 w-7 h-7 rounded-full flex items-center justify-center text-xs font-bold mt-0.5 ${
          isUser ? "bg-indigo-600 text-white" : "bg-zinc-700 text-zinc-300"
        }`}
      >
        {isUser ? "U" : "A"}
      </div>

      {/* Content column */}
      <div
        className={`flex flex-col gap-1.5 min-w-0 ${
          isUser ? "items-end flex-1" : "flex-1"
        }`}
      >
        {/* ── Reasoning / Thinking panel ── */}
        {(message.reasoning || message.isReasoning) && (
          <ThinkingPanel
            content={message.reasoning}
            isStreaming={!!message.isReasoning}
          />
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
          <InterruptCard
            interrupt={message.interrupt}
            onDecision={onInterruptDecision}
          />
        )}

        {/* ── Main message bubble ── */}
        {(message.content || (message.isStreaming && !message.interrupt)) && (
          <div
            className={`rounded-2xl px-4 py-3 text-sm leading-relaxed ${
              isUser
                ? "bg-indigo-900/50 text-indigo-100 rounded-tr-sm max-w-[85%]"
                : "bg-zinc-800 text-zinc-100 rounded-tl-sm w-full"
            }`}
          >
            {isUser ? (
              <span className="whitespace-pre-wrap break-words">
                {message.content}
              </span>
            ) : (
              <div className="prose">
                <ReactMarkdown
                  remarkPlugins={[remarkGfm]}
                  components={{
                    // Fenced code blocks with copy button
                    code({ className, children, ...props }) {
                      const isBlock = !!className?.startsWith("language-");
                      if (isBlock) {
                        return (
                          <CodeBlock
                            language={
                              className?.replace("language-", "") ?? ""
                            }
                          >
                            {String(children).replace(/\n$/, "")}
                          </CodeBlock>
                        );
                      }
                      return (
                        <code className={className} {...props}>
                          {children}
                        </code>
                      );
                    },
                    // Open links in new tab
                    a({ children, href }) {
                      return (
                        <a
                          href={href}
                          target="_blank"
                          rel="noopener noreferrer"
                        >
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
                  <span className="inline-block w-1.5 h-4 bg-indigo-400 ml-0.5 animate-pulse rounded-sm align-middle" />
                )}
              </div>
            )}

            {/* Empty streaming dots */}
            {message.isStreaming && !message.content && (
              <div className="flex gap-1 items-center py-0.5">
                <span className="w-1.5 h-1.5 bg-zinc-500 rounded-full animate-bounce [animation-delay:0ms]" />
                <span className="w-1.5 h-1.5 bg-zinc-500 rounded-full animate-bounce [animation-delay:150ms]" />
                <span className="w-1.5 h-1.5 bg-zinc-500 rounded-full animate-bounce [animation-delay:300ms]" />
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
          <div className="flex items-center gap-3 opacity-0 group-hover:opacity-100 transition-opacity duration-150">
            {isUser && onEdit && (
              <button
                onClick={() => onEdit(message.content)}
                className="text-[11px] text-zinc-600 hover:text-zinc-400 flex items-center gap-1 transition-colors"
              >
                ✎ Edit
              </button>
            )}
            {!isUser && onRegenerate && (
              <button
                onClick={onRegenerate}
                className="text-[11px] text-zinc-600 hover:text-zinc-400 flex items-center gap-1 transition-colors"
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

function ThinkingPanel({
  content,
  isStreaming,
}: {
  content?: string;
  isStreaming: boolean;
}) {
  const [open, setOpen] = useState(isStreaming);

  return (
    <div className="w-full">
      <button
        onClick={() => setOpen((o) => !o)}
        className="flex items-center gap-1.5 text-xs text-amber-400/70 hover:text-amber-300 mb-1 transition-colors"
      >
        <span
          className={`transition-transform duration-150 ${open ? "rotate-90" : ""}`}
        >
          ▶
        </span>
        <span className="font-medium">Thinking</span>
        {isStreaming && (
          <span className="w-1.5 h-1.5 rounded-full bg-amber-400 animate-pulse ml-0.5" />
        )}
      </button>
      {open && (
        <div className="ml-3 pl-3 border-l border-amber-500/20 bg-amber-950/10 rounded-r-lg p-2.5 text-xs text-amber-100/60 font-mono leading-relaxed whitespace-pre-wrap break-words">
          {content}
          {isStreaming && (
            <span className="inline-block w-1 h-3 bg-amber-400 ml-0.5 animate-pulse rounded-sm align-middle" />
          )}
        </div>
      )}
    </div>
  );
}

/* ── Helpers ────────────────────────────────────────────────── */

function formatAgentName(name: string): string {
  return name
    .split("_")
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(" ");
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
      <div className="flex items-center justify-between text-[11px] text-zinc-500">
        <span>Subagents</span>
        <span>
          {completed}/{total} complete
        </span>
      </div>
      <div className="h-0.5 rounded-full bg-zinc-700/60 overflow-hidden">
        <div
          className="h-full rounded-full bg-indigo-500/60 transition-all duration-500"
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}

/* ── Subagent card ───────────────────────────────────────────── */

function SubagentCard({ step }: { step: Step }) {
  const [expanded, setExpanded] = useState(step.status === "running");

  const statusColors = {
    running: "text-yellow-400",
    completed: "text-green-400",
    error: "text-red-400",
  };
  const statusIcons = {
    running: (
      <span className="inline-block w-3 h-3 border-2 border-yellow-400/30 border-t-yellow-400 rounded-full animate-spin" />
    ),
    completed: <span className="text-green-400">✓</span>,
    error: <span className="text-red-400">✕</span>,
  };

  const elapsed =
    step.status === "completed"
      ? getElapsed(step.startedAt, step.completedAt)
      : null;

  return (
    <div className="w-full bg-zinc-800/40 border border-zinc-700/30 rounded-xl overflow-hidden text-xs">
      {/* Header */}
      <button
        onClick={() => setExpanded((e) => !e)}
        className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-zinc-800/60 transition-colors"
      >
        <span className="flex-shrink-0">{statusIcons[step.status]}</span>
        <span className="font-medium text-zinc-200 flex-1">
          {formatAgentName(step.agent)}
        </span>
        {elapsed && (
          <span className="text-zinc-500 text-[10px]">{elapsed}</span>
        )}
        <span
          className={`text-[10px] capitalize ${statusColors[step.status]}`}
        >
          {step.status}
        </span>
        <span
          className={`text-zinc-600 text-[10px] transition-transform duration-150 ${
            expanded ? "rotate-90" : ""
          }`}
        >
          ▶
        </span>
      </button>

      {/* Content */}
      {expanded && (
        <div className="border-t border-zinc-700/30 px-3 py-2.5 text-zinc-400 font-mono text-[11px] whitespace-pre-wrap break-words leading-relaxed max-h-40 overflow-y-auto">
          {step.content ? (
            <>
              {step.content}
              {step.status === "running" && (
                <span className="inline-block w-1 h-3 bg-zinc-500 ml-0.5 animate-pulse rounded-sm align-middle" />
              )}
            </>
          ) : (
            <span className="text-zinc-600 animate-pulse">Working…</span>
          )}
        </div>
      )}
    </div>
  );
}

/* ── Synthesis indicator ─────────────────────────────────────── */

function SynthesisIndicator({ count }: { count: number }) {
  return (
    <div className="flex items-center gap-2 rounded-lg bg-indigo-950/30 border border-indigo-500/20 px-3 py-2 text-xs text-indigo-300/70">
      <span className="inline-block w-3 h-3 border-2 border-indigo-400/30 border-t-indigo-400 rounded-full animate-spin flex-shrink-0" />
      Synthesizing results from {count} subagent{count !== 1 ? "s" : ""}…
    </div>
  );
}

/* ── Tool call item ──────────────────────────────────────────── */

function ToolCallItem({ toolCall }: { toolCall: ToolCall }) {
  const colors = {
    pending: "text-zinc-500",
    running: "text-yellow-400",
    completed: "text-green-400",
    error: "text-red-400",
  };
  const icons = {
    pending: "○",
    running: "⟳",
    completed: "✓",
    error: "✕",
  };

  return (
    <div className="w-full bg-zinc-800/40 border border-zinc-700/40 rounded-xl overflow-hidden text-xs">
      {/* Header */}
      <div className="flex items-center gap-2 px-3 py-2">
        <span
          className={`${colors[toolCall.state]} ${
            toolCall.state === "running" ? "animate-spin" : ""
          }`}
        >
          {icons[toolCall.state]}
        </span>
        <span className="font-mono text-zinc-200 font-medium">
          {toolCall.name}
        </span>
        <span
          className={`ml-auto text-[10px] capitalize ${colors[toolCall.state]}`}
        >
          {toolCall.state}
        </span>
      </div>

      {/* Args */}
      {toolCall.args && Object.keys(toolCall.args).length > 0 && (
        <details className="group/args border-t border-zinc-700/40">
          <summary className="cursor-pointer list-none px-3 py-1.5 text-zinc-500 hover:text-zinc-400 flex items-center gap-1.5 transition-colors">
            <span className="group-open/args:rotate-90 transition-transform inline-block text-[10px]">
              ▶
            </span>
            <span>Input</span>
          </summary>
          <div className="px-3 pb-2.5">
            <pre className="text-zinc-400 text-[11px] overflow-x-auto leading-relaxed">
              {JSON.stringify(toolCall.args, null, 2)}
            </pre>
          </div>
        </details>
      )}

      {/* Result */}
      {toolCall.result && (
        <div className="border-t border-zinc-700/40 px-3 py-2">
          <div className="text-[10px] text-zinc-500 uppercase tracking-wider mb-1">
            Output
          </div>
          <div className="text-zinc-300 text-[11px] font-mono whitespace-pre-wrap max-h-28 overflow-y-auto leading-relaxed">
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
    <div className="w-full border border-yellow-500/30 bg-yellow-950/20 rounded-xl p-3.5">
      <div className="flex items-center gap-2 mb-2.5">
        <span className="text-yellow-400 text-base">⚠</span>
        <span className="text-yellow-200 font-semibold text-xs">
          Human Approval Required
        </span>
      </div>

      {interrupt.tool && (
        <div className="text-xs text-zinc-400 mb-1">
          Tool:{" "}
          <span className="text-zinc-200 font-mono">{interrupt.tool}</span>
        </div>
      )}

      {interrupt.description && (
        <p className="text-xs text-zinc-300 mb-3 leading-relaxed">
          {interrupt.description}
        </p>
      )}

      {interrupt.args && Object.keys(interrupt.args).length > 0 && (
        <div className="mb-3 p-2.5 bg-zinc-800/60 rounded-lg border border-zinc-700/40">
          <pre className="text-[11px] text-zinc-400 overflow-x-auto leading-relaxed">
            {JSON.stringify(interrupt.args, null, 2)}
          </pre>
        </div>
      )}

      <div className="flex gap-2">
        <button
          onClick={() => onDecision({ type: "approve" })}
          className="flex-1 text-xs py-1.5 px-3 rounded-lg bg-green-700/30 hover:bg-green-600/40 text-green-200 border border-green-600/30 transition-colors"
        >
          ✓ Approve
        </button>
        <button
          onClick={() => onDecision({ type: "reject", reason: "User rejected" })}
          className="flex-1 text-xs py-1.5 px-3 rounded-lg bg-red-900/30 hover:bg-red-800/40 text-red-200 border border-red-700/30 transition-colors"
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
    <div className="w-full border border-indigo-500/30 bg-indigo-950/20 rounded-xl overflow-hidden text-xs">
      <button
        onClick={() => setExpanded((e) => !e)}
        className="w-full flex items-center gap-2 px-3 py-2 border-b border-indigo-500/20 text-left hover:bg-indigo-950/10 transition-colors"
      >
        <span className="text-indigo-400">◈</span>
        <span className="text-indigo-200 font-medium">Structured Output</span>
        <span className={`ml-auto text-indigo-500 transition-transform ${expanded ? "rotate-90" : ""}`}>
          ▶
        </span>
      </button>
      {expanded && (
        <div className="p-3">
          <pre className="text-indigo-100/70 overflow-x-auto text-[11px] leading-relaxed">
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

  // Auto-scroll source preview to bottom while streaming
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
    <div className="w-full border border-zinc-700/50 rounded-xl overflow-hidden">
      {/* Header */}
      <div className="flex items-center gap-2 px-3 py-2 bg-zinc-800/70 border-b border-zinc-700/40">
        <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-indigo-500/20 text-indigo-300 uppercase tracking-wider shrink-0">
          {artifact.artifact_type}
        </span>
        <span className="text-xs text-zinc-300 font-medium flex-1 truncate">
          {artifact.title || "Artifact"}
        </span>
        {isStreaming ? (
          <span className="flex items-center gap-1.5 text-[10px] text-indigo-300/70 shrink-0">
            <span className="w-1.5 h-1.5 rounded-full bg-indigo-400 animate-pulse" />
            Generating…
          </span>
        ) : (
          <>
            <button
              onClick={handleCopy}
              className="text-[10px] text-zinc-500 hover:text-zinc-300 transition-colors shrink-0"
            >
              {copied ? "✓ Copied" : "Copy"}
            </button>
            <button
              onClick={() => setViewSource((v) => !v)}
              className={`text-[10px] transition-colors shrink-0 ${
                viewSource ? "text-indigo-400" : "text-zinc-500 hover:text-zinc-300"
              }`}
            >
              {viewSource ? "Preview" : "Source"}
            </button>
          </>
        )}
      </div>

      {/* Content */}
      {isStreaming ? (
        // Streaming: show scrolling source code with cursor
        <div className="relative bg-zinc-950/60">
          <pre
            ref={sourceRef}
            className="p-3 text-[11px] text-zinc-500 font-mono whitespace-pre-wrap break-words leading-relaxed max-h-52 overflow-y-auto"
          >
            {artifact.content}
            <span className="inline-block w-1 h-3 bg-indigo-400 ml-0.5 animate-pulse rounded-sm align-middle" />
          </pre>
          {/* Fade at bottom */}
          <div className="absolute bottom-0 left-0 right-0 h-6 bg-gradient-to-t from-zinc-950/80 to-transparent pointer-events-none" />
        </div>
      ) : viewSource ? (
        <div className="bg-zinc-900/60 max-h-80 overflow-y-auto">
          <pre className="p-3 text-[11px] text-zinc-400 font-mono whitespace-pre-wrap break-words leading-relaxed">
            {artifact.content}
          </pre>
        </div>
      ) : isSvg ? (
        <div
          className="p-4 bg-zinc-900/40 flex items-center justify-center min-h-[180px] overflow-auto"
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

function CodeBlock({
  language,
  children,
}: {
  language: string;
  children: string;
}) {
  const [copied, setCopied] = useState(false);

  const handleCopy = () => {
    navigator.clipboard.writeText(children).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    });
  };

  return (
    <div className="my-2 rounded-lg overflow-hidden border border-zinc-700/60">
      {/* Language bar */}
      <div className="flex items-center justify-between px-3 py-1.5 bg-zinc-800/80 border-b border-zinc-700/60">
        <span className="text-[10px] text-zinc-500 font-mono">
          {language || "code"}
        </span>
        <button
          onClick={handleCopy}
          className="text-[10px] text-zinc-500 hover:text-zinc-300 transition-colors"
        >
          {copied ? "✓ Copied" : "Copy"}
        </button>
      </div>
      {/* Code */}
      <pre className="!m-0 !rounded-none !border-0 !rounded-b-lg">
        <code>{children}</code>
      </pre>
    </div>
  );
}
