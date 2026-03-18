"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import MessageBubble, {
  type Artifact,
  type Message,
  type Step,
  type ToolCall,
} from "./MessageBubble";
import { Prism as SyntaxHighlighter } from "react-syntax-highlighter";
import { okaidia } from "react-syntax-highlighter/dist/esm/styles/prism";

/* ── Constants ──────────────────────────────────────────────── */

const BACKEND_URL = "/api";
const THREAD_KEY = "gpa_thread_id";
const SUBAGENT_NAMES = new Set(["research_agent", "code_agent", "writing_agent"]);

const EXT_TO_LANG: Record<string, string> = {
  py: "python", js: "javascript", ts: "typescript", tsx: "tsx", jsx: "jsx",
  css: "css", scss: "scss", html: "html", json: "json", md: "markdown",
  sh: "bash", bash: "bash", yml: "yaml", yaml: "yaml", rs: "rust",
  go: "go", java: "java", cpp: "cpp", c: "c", cs: "csharp",
  rb: "ruby", php: "php", sql: "sql", xml: "xml", toml: "toml",
};

/* ── Helpers ────────────────────────────────────────────────── */

function newId() {
  return Math.random().toString(36).slice(2, 10);
}

/* ── Types ──────────────────────────────────────────────────── */

/** A single entry in the thread's checkpoint history (time travel). */
type HistoryEntry = {
  checkpointId: string;
  createdAt: string;
  messageCount: number;
  next: string[];
};

/** Data for the sandbox file/artifact viewer modal. */
type SandboxModalData =
  | { kind: "file"; path: string; name: string; content: string; isEditing: boolean; editContent: string }
  | { kind: "artifact"; id: string; artifact_type: "html" | "svg"; title?: string; content: string };

/**
 * Unified shape of every SSE data packet from the backend.
 * All fields are optional — switch on `type` to narrow.
 */
type SSEData = {
  type: string;
  // token / reasoning / subagent_token
  content?: string;
  agent?: string;
  // thread metadata
  thread_id?: string;
  checkpoint_id?: string;
  // tool events
  tool?: string;
  tool_call_id?: string;
  args?: Record<string, unknown>;
  result?: string;
  // HITL
  value?: {
    tool?: string;
    args?: Record<string, unknown>;
    description?: string;
  };
  // structured output / generative UI
  data?: unknown;
  component?: string;
  props?: Record<string, unknown>;
  // artifacts
  artifact_id?: string;
  artifact_type?: string;
  title?: string;
  // error
  message?: string;
};

/* ── Component ──────────────────────────────────────────────── */

export default function ChatInterface() {
  /* ── state ── */
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [threadId, setThreadId] = useState<string | null>(null);
  const [isStreaming, setIsStreaming] = useState(false);
  const [hasInterrupt, setHasInterrupt] = useState(false);
  const [threadHistory, setThreadHistory] = useState<HistoryEntry[]>([]);
  const [showHistory, setShowHistory] = useState(false);
  const [showArtifacts, setShowArtifacts] = useState(false);
  const [artifactFiles, setArtifactFiles] = useState<{ path: string; name: string }[]>([]);
  const [artifactModal, setArtifactModal] = useState<{ path: string; name: string; content: string } | null>(null);
  // Message queue — messages sent while a stream is in progress
  const [queuedCount, setQueuedCount] = useState(0);
  const [showSandbox, setShowSandbox] = useState(false);
  const [sandboxFiles, setSandboxFiles] = useState<{ path: string; name: string }[]>([]);
  const [sandboxModal, setSandboxModal] = useState<SandboxModalData | null>(null);
  const [attachedFiles, setAttachedFiles] = useState<{ name: string; content: string; binary: boolean; file: File }[]>([]);

  /* ── refs ── */
  const bottomRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const chatFileInputRef = useRef<HTMLInputElement>(null);
  const sandboxUploadRef = useRef<HTMLInputElement>(null);
  /** ID of the assistant message currently being streamed into */
  const assistantIdRef = useRef<string>("");
  /** Current threadId without needing a dep in callbacks */
  const threadIdRef = useRef<string | null>(null);
  /** Whether a stream is active (avoids stale closure in callbacks) */
  const isStreamingRef = useRef(false);
  /** Queue of messages to send after the current stream ends */
  const messageQueueRef = useRef<string[]>([]);

  /* ── bootstrap: restore thread from localStorage ── */
  useEffect(() => {
    const saved = localStorage.getItem(THREAD_KEY);
    if (saved) setThreadId(saved);
  }, []);

  /* ── keep threadId ref + localStorage in sync ── */
  useEffect(() => {
    threadIdRef.current = threadId;
    if (threadId) localStorage.setItem(THREAD_KEY, threadId);
  }, [threadId]);

  /* ── refresh workspace file lists when a stream finishes and any sidebar is open ── */
  useEffect(() => {
    if (isStreaming) return;
    if (!showArtifacts && !showSandbox) return;
    fetch(`${BACKEND_URL}/workspace`)
      .then((r) => r.json())
      .then((d) => {
        const files = d.files ?? [];
        if (showArtifacts) setArtifactFiles(files);
        if (showSandbox) setSandboxFiles(files);
      })
      .catch(() => {});
  }, [isStreaming, showArtifacts, showSandbox]);

  /* ── auto-scroll on new content ── */
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  /* ─────────────────────────────────────────────────────────────
     processSSEStream — shared parser used by /chat and /resume
  ───────────────────────────────────────────────────────────── */
  const processSSEStream = useCallback(
    async (response: Response, assistantId: string) => {
      if (!response.body) return;
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        // SSE events are separated by double newline
        const parts = buffer.split("\n\n");
        buffer = parts.pop() ?? "";

        for (const part of parts) {
          const line = part.trim();
          if (!line.startsWith("data: ")) continue;

          let data: SSEData;
          try {
            data = JSON.parse(line.slice(6));
          } catch {
            continue;
          }

          switch (data.type) {
            /* ── Overview: resolve the live thread id ── */
            case "thread_id":
              if (data.thread_id) setThreadId(data.thread_id);
              break;

            /* ── Markdown message: main assistant text tokens ── */
            case "token":
              if (data.content) {
                setMessages((prev) =>
                  prev.map((m) =>
                    m.id === assistantId
                      ? { ...m, content: m.content + data.content }
                      : m
                  )
                );
              }
              break;

            /* ── Reasoning tokens: thinking / extended reasoning ── */
            case "reasoning":
              if (data.content) {
                setMessages((prev) =>
                  prev.map((m) =>
                    m.id === assistantId
                      ? {
                          ...m,
                          reasoning: (m.reasoning ?? "") + data.content,
                          isReasoning: true,
                        }
                      : m
                  )
                );
              }
              break;

            /* ── Subagent step tokens (join / rejoin streams) ── */
            case "subagent_token":
              if (data.content && data.agent) {
                const agentName = data.agent;
                setMessages((prev) =>
                  prev.map((m) => {
                    if (m.id !== assistantId) return m;
                    const steps: Step[] = m.steps ?? [];
                    // Find the last running step for this agent
                    let found = false;
                    const updated = [...steps].reverse().map((s) => {
                      if (
                        !found &&
                        s.agent === agentName &&
                        s.status === "running"
                      ) {
                        found = true;
                        return { ...s, content: s.content + data.content! };
                      }
                      return s;
                    });
                    updated.reverse();
                    if (found) return { ...m, steps: updated };
                    // Fallback: create step if tool_start was missed
                    return {
                      ...m,
                      steps: [
                        ...steps,
                        {
                          id: newId(),
                          agent: agentName,
                          content: data.content!,
                          status: "running" as const,
                          startedAt: Date.now(),
                        },
                      ],
                    };
                  })
                );
              }
              break;

            /* ── Tool calling: tool started ── */
            case "tool_start":
              if (data.tool) {
                if (SUBAGENT_NAMES.has(data.tool)) {
                  // Subagent: create a Step with status tracking
                  const newStep: Step = {
                    id: data.tool_call_id ?? data.tool + "_" + newId(),
                    agent: data.tool,
                    content: "",
                    status: "running",
                    startedAt: Date.now(),
                  };
                  setMessages((prev) =>
                    prev.map((m) =>
                      m.id === assistantId
                        ? { ...m, steps: [...(m.steps ?? []), newStep] }
                        : m
                    )
                  );
                } else {
                  // Regular tool: add to toolCalls
                  const newCall: ToolCall = {
                    name: data.tool,
                    tool_call_id:
                      data.tool_call_id ?? data.tool + "_" + newId(),
                    args: data.args ?? {},
                    state: "running",
                  };
                  setMessages((prev) =>
                    prev.map((m) =>
                      m.id === assistantId
                        ? {
                            ...m,
                            toolCalls: [...(m.toolCalls ?? []), newCall],
                          }
                        : m
                    )
                  );
                }
              }
              break;

            /* ── Tool calling: tool completed ── */
            case "tool_end":
              if (data.tool) {
                if (SUBAGENT_NAMES.has(data.tool)) {
                  // Subagent: mark the matching step as completed
                  const tcId = data.tool_call_id;
                  setMessages((prev) =>
                    prev.map((m) => {
                      if (m.id !== assistantId) return m;
                      let found = false;
                      const steps = (m.steps ?? []).map((s) => {
                        if (
                          !found &&
                          s.status === "running" &&
                          (tcId ? s.id === tcId : s.agent === data.tool)
                        ) {
                          found = true;
                          return {
                            ...s,
                            status: "completed" as const,
                            completedAt: Date.now(),
                          };
                        }
                        return s;
                      });
                      return { ...m, steps };
                    })
                  );
                } else {
                  // Regular tool: mark the matching toolCall as completed
                  setMessages((prev) =>
                    prev.map((m) => {
                      if (m.id !== assistantId) return m;
                      let updated = false;
                      const newCalls = [...(m.toolCalls ?? [])]
                        .reverse()
                        .map((tc) => {
                          if (
                            !updated &&
                            tc.name === data.tool &&
                            tc.state === "running"
                          ) {
                            updated = true;
                            return {
                              ...tc,
                              state: "completed" as const,
                              result: data.result,
                            };
                          }
                          return tc;
                        })
                        .reverse();
                      return { ...m, toolCalls: newCalls };
                    })
                  );
                }
              }
              break;

            /* ── Human-in-the-loop: interrupt for approval ── */
            case "interrupt":
              if (data.value) {
                setHasInterrupt(true);
                setMessages((prev) =>
                  prev.map((m) =>
                    m.id === assistantId
                      ? { ...m, interrupt: data.value, isStreaming: false }
                      : m
                  )
                );
              }
              break;

            /* ── Structured output card ── */
            case "structured_output":
              if (data.data !== undefined) {
                setMessages((prev) =>
                  prev.map((m) =>
                    m.id === assistantId
                      ? { ...m, structuredOutput: data.data }
                      : m
                  )
                );
              }
              break;

            /* ── Time travel: checkpoint emitted after each run ── */
            case "checkpoint":
              if (data.checkpoint_id) {
                setMessages((prev) =>
                  prev.map((m) =>
                    m.id === assistantId
                      ? { ...m, checkpointId: data.checkpoint_id }
                      : m
                  )
                );
              }
              break;

            /* ── Artifact streaming: start / chunk / end ── */
            case "artifact_start":
              if (data.artifact_id && data.artifact_type) {
                const newArtifact: Artifact = {
                  id: data.artifact_id,
                  artifact_type: data.artifact_type as "html" | "svg",
                  title: data.title,
                  content: "",
                  isStreaming: true,
                };
                setMessages((prev) =>
                  prev.map((m) => {
                    if (m.id !== assistantId) return m;
                    const existing = (m.artifacts ?? []).some((a) => a.id === data.artifact_id);
                    if (existing) return m;
                    return { ...m, artifacts: [...(m.artifacts ?? []), newArtifact] };
                  })
                );
              }
              break;

            case "artifact_chunk":
              if (data.artifact_id && data.content) {
                setMessages((prev) =>
                  prev.map((m) => {
                    if (m.id !== assistantId) return m;
                    const artifacts = (m.artifacts ?? []).map((a) =>
                      a.id === data.artifact_id
                        ? { ...a, content: a.content + data.content }
                        : a
                    );
                    return { ...m, artifacts };
                  })
                );
              }
              break;

            case "artifact_end":
              if (data.artifact_id) {
                setMessages((prev) =>
                  prev.map((m) => {
                    if (m.id !== assistantId) return m;
                    const artifacts = (m.artifacts ?? []).map((a) =>
                      a.id === data.artifact_id ? { ...a, isStreaming: false } : a
                    );
                    return { ...m, artifacts };
                  })
                );
              }
              break;

            /* ── Artifact: legacy single-event format (fallback) ── */
            case "artifact":
              if (data.artifact_id && data.artifact_type && data.content !== undefined) {
                const newArtifact: Artifact = {
                  id: data.artifact_id,
                  artifact_type: data.artifact_type as "html" | "svg",
                  title: data.title,
                  content: data.content,
                  isStreaming: false,
                };
                setMessages((prev) =>
                  prev.map((m) => {
                    if (m.id !== assistantId) return m;
                    const existing = (m.artifacts ?? []).some((a) => a.id === data.artifact_id);
                    if (existing) {
                      // Update existing artifact instead of duplicating
                      return { ...m, artifacts: (m.artifacts ?? []).map((a) => a.id === data.artifact_id ? newArtifact : a) };
                    }
                    return { ...m, artifacts: [...(m.artifacts ?? []), newArtifact] };
                  })
                );
              }
              break;

            /* ── Generative UI: custom component from agent ── */
            case "ui":
              // The agent can push arbitrary UI cards via custom events.
              // We store them in structuredOutput so the same card renders.
              if (data.props !== undefined) {
                setMessages((prev) =>
                  prev.map((m) =>
                    m.id === assistantId
                      ? {
                          ...m,
                          structuredOutput: {
                            _component: data.component,
                            ...data.props,
                          },
                        }
                      : m
                  )
                );
              }
              break;

            /* ── Error ── */
            case "error":
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === assistantId
                    ? {
                        ...m,
                        content: `⚠ ${data.message}`,
                        isStreaming: false,
                        isReasoning: false,
                      }
                    : m
                )
              );
              break;

            /* ── Done: stream finished ── */
            case "done":
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === assistantId
                    ? { ...m, isStreaming: false, isReasoning: false }
                    : m
                )
              );
              break;
          }
        }
      }
    },
    []
  );

  /* ─────────────────────────────────────────────────────────────
     sendMessage — main send function (also handles queued msgs)
  ───────────────────────────────────────────────────────────── */
  const sendMessage = useCallback(
    async (
      text: string,
      opts?: { checkpointId?: string; skipQueue?: boolean }
    ) => {
      if (!text.trim()) return;

      // Message queues: buffer if a stream is already running
      if (isStreamingRef.current && !opts?.skipQueue) {
        messageQueueRef.current.push(text);
        setQueuedCount(messageQueueRef.current.length);
        return;
      }

      isStreamingRef.current = true;
      setIsStreaming(true);

      const tid = threadIdRef.current;

      // Add user message
      const userMsg: Message = { id: newId(), role: "user", content: text };
      setMessages((prev) => [...prev, userMsg]);

      // Placeholder assistant message
      const assistantId = newId();
      assistantIdRef.current = assistantId;
      setMessages((prev) => [
        ...prev,
        { id: assistantId, role: "assistant", content: "", isStreaming: true },
      ]);

      try {
        const response = await fetch(`${BACKEND_URL}/chat`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            message: text,
            thread_id: tid,
            ...(opts?.checkpointId && { checkpoint_id: opts.checkpointId }),
          }),
        });

        if (!response.ok || !response.body) {
          throw new Error(`Server error: ${response.status}`);
        }

        await processSSEStream(response, assistantId);
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Unknown error";
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantId
              ? { ...m, content: `⚠ ${msg}`, isStreaming: false }
              : m
          )
        );
      } finally {
        isStreamingRef.current = false;
        setIsStreaming(false);
        // Clear any lingering streaming state
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantId
              ? { ...m, isStreaming: false, isReasoning: false }
              : m
          )
        );
        // Message queues: process next queued message
        const next = messageQueueRef.current.shift();
        setQueuedCount(messageQueueRef.current.length);
        if (next) {
          setTimeout(() => sendMessage(next, { skipQueue: true }), 0);
        }
      }
    },
    [processSSEStream]
  );

  /* ─────────────────────────────────────────────────────────────
     File attachment helpers
  ───────────────────────────────────────────────────────────── */
  const TEXT_EXTS = new Set([
    "txt","md","py","js","ts","tsx","jsx","json","csv","html","htm","css","scss",
    "sh","bash","yaml","yml","toml","xml","sql","rs","go","java","cpp","c","rb","php",
    "r","scala","kt","swift","vue","svelte","astro","env","conf","cfg","ini","log",
  ]);

  const handleChatFileSelect = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files ?? []);
    if (!files.length) return;
    const next = await Promise.all(
      files.map(async (f) => {
        const ext = f.name.split(".").pop()?.toLowerCase() ?? "";
        const isText = f.type.startsWith("text/") || TEXT_EXTS.has(ext);
        if (isText) {
          const content = await f.text();
          return { name: f.name, content, binary: false, file: f };
        }
        return { name: f.name, content: "", binary: true, file: f };
      })
    );
    setAttachedFiles((prev) => [...prev, ...next]);
    e.target.value = "";
  };

  const handleSandboxPull = async () => {
    try {
      const syncRes = await fetch(`${BACKEND_URL}/workspace/sync`, { method: "POST" });
      const report = await syncRes.json();
      console.log("[sandbox pull]", report);
      const res = await fetch(`${BACKEND_URL}/workspace`);
      const data = await res.json();
      setSandboxFiles(data.files ?? []);
      if (showArtifacts) setArtifactFiles(data.files ?? []);
    } catch { /* ignore */ }
  };

  const handleSandboxUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files ?? []);
    if (!files.length) return;
    const formData = new FormData();
    files.forEach((f) => formData.append("files", f));
    try {
      await fetch(`${BACKEND_URL}/workspace/upload`, { method: "POST", body: formData });
      const res = await fetch(`${BACKEND_URL}/workspace`);
      const data = await res.json();
      setSandboxFiles(data.files ?? []);
      if (showArtifacts) setArtifactFiles(data.files ?? []);
    } catch { /* ignore */ }
    e.target.value = "";
  };

  /* ─────────────────────────────────────────────────────────────
     handleSend — called by textarea / send button
  ───────────────────────────────────────────────────────────── */
  const handleSend = async () => {
    const text = input.trim();
    if (!text && attachedFiles.length === 0) return;
    if (hasInterrupt) return;

    setInput("");
    if (textareaRef.current) textareaRef.current.style.height = "auto";

    const files = attachedFiles;
    setAttachedFiles([]);

    // Upload all attached files to workspace
    if (files.length > 0) {
      const formData = new FormData();
      files.forEach((a) => formData.append("files", a.file));
      try {
        await fetch(`${BACKEND_URL}/workspace/upload`, { method: "POST", body: formData });
      } catch { /* ignore upload errors — file content is still inlined below */ }
    }

    // Build message with inlined text file content
    let messageText = text;
    if (files.length > 0) {
      const fileSection = files
        .map((a) => {
          if (!a.binary && a.content) {
            const ext = a.name.split(".").pop()?.toLowerCase() ?? "";
            const lang = EXT_TO_LANG[ext] ?? "";
            return `\n\n📎 **${a.name}**:\n\`\`\`${lang}\n${a.content}\n\`\`\``;
          }
          return `\n\n📎 **${a.name}** (binary file — uploaded to workspace)`;
        })
        .join("");
      messageText = text
        ? text + fileSection
        : `I'm sharing ${files.length} file${files.length > 1 ? "s" : ""} with you:` + fileSection;
    }

    sendMessage(messageText);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void handleSend();
    }
  };

  const handleInputChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    setInput(e.target.value);
    e.target.style.height = "auto";
    e.target.style.height = Math.min(e.target.scrollHeight, 160) + "px";
  };

  /* ─────────────────────────────────────────────────────────────
     Branching chat — edit a previous human message
  ───────────────────────────────────────────────────────────── */
  const handleEdit = (messageId: string, newContent: string) => {
    const idx = messages.findIndex((m) => m.id === messageId);
    if (idx === -1) return;
    // Drop everything from this message onward and resend
    setMessages((prev) => prev.slice(0, idx));
    sendMessage(newContent, { skipQueue: true });
  };

  /* ─────────────────────────────────────────────────────────────
     Branching chat — regenerate the last AI response
  ───────────────────────────────────────────────────────────── */
  const handleRegenerate = (messageId: string) => {
    const idx = messages.findIndex((m) => m.id === messageId);
    if (idx <= 0) return;
    const prev = messages[idx - 1];
    if (prev.role !== "user") return;
    setMessages((msgs) => msgs.slice(0, idx - 1));
    sendMessage(prev.content, { skipQueue: true });
  };

  /* ─────────────────────────────────────────────────────────────
     Human-in-the-loop — resume after interrupt decision
  ───────────────────────────────────────────────────────────── */
  const handleInterruptDecision = async (decision: {
    type: string;
    reason?: string;
  }) => {
    const tid = threadIdRef.current;
    if (!tid) return;
    const assistantId = assistantIdRef.current;

    setHasInterrupt(false);
    setMessages((prev) =>
      prev.map((m) =>
        m.id === assistantId
          ? { ...m, interrupt: undefined, isStreaming: true }
          : m
      )
    );

    isStreamingRef.current = true;
    setIsStreaming(true);

    try {
      const response = await fetch(`${BACKEND_URL}/resume`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ thread_id: tid, decision }),
      });
      if (!response.ok || !response.body) {
        throw new Error(`Resume error: ${response.status}`);
      }
      await processSSEStream(response, assistantId);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Unknown error";
      setMessages((prev) =>
        prev.map((m) =>
          m.id === assistantId
            ? {
                ...m,
                content: (m.content || "") + `\n⚠ ${msg}`,
                isStreaming: false,
              }
            : m
        )
      );
    } finally {
      isStreamingRef.current = false;
      setIsStreaming(false);
      setMessages((prev) =>
        prev.map((m) =>
          m.id === assistantId
            ? { ...m, isStreaming: false, isReasoning: false }
            : m
        )
      );
    }
  };

  /* ─────────────────────────────────────────────────────────────
     Time travel — load thread checkpoint history
  ───────────────────────────────────────────────────────────── */
  const loadHistory = async () => {
    const tid = threadIdRef.current;
    if (!tid) return;
    try {
      const res = await fetch(`${BACKEND_URL}/threads/${tid}/history`);
      const json = await res.json();
      setThreadHistory(json.history ?? []);
    } catch {
      setThreadHistory([]);
    }
    setShowHistory(true);
  };

  /* ─────────────────────────────────────────────────────────────
     Time travel — fork execution from a past checkpoint
  ───────────────────────────────────────────────────────────── */
  const handleTimeTravel = (checkpointId: string) => {
    setMessages([]);
    setShowHistory(false);
    // Re-invoke the graph from the selected checkpoint with no new input
    // The backend will replay state from that point forward
    const assistantId = newId();
    assistantIdRef.current = assistantId;
    setMessages([
      {
        id: assistantId,
        role: "assistant",
        content: "",
        isStreaming: true,
      },
    ]);
    isStreamingRef.current = true;
    setIsStreaming(true);

    fetch(`${BACKEND_URL}/time-travel`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        thread_id: threadIdRef.current,
        checkpoint_id: checkpointId,
      }),
    })
      .then((res) => {
        if (!res.ok || !res.body) throw new Error(`Error: ${res.status}`);
        return processSSEStream(res, assistantId);
      })
      .catch((err) => {
        const msg = err instanceof Error ? err.message : "Unknown error";
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantId
              ? { ...m, content: `⚠ ${msg}`, isStreaming: false }
              : m
          )
        );
      })
      .finally(() => {
        isStreamingRef.current = false;
        setIsStreaming(false);
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantId
              ? { ...m, isStreaming: false, isReasoning: false }
              : m
          )
        );
      });
  };

  /* ── Artifacts ── */
  const loadArtifacts = async () => {
    if (showArtifacts) {
      setShowArtifacts(false);
      return;
    }
    try {
      const res = await fetch(`${BACKEND_URL}/workspace`);
      const data = await res.json();
      setArtifactFiles(data.files ?? []);
    } catch {
      setArtifactFiles([]);
    }
    setShowArtifacts(true);
  };

  const deleteArtifact = async (e: React.MouseEvent, file: { path: string; name: string }) => {
    e.stopPropagation();
    await fetch(`${BACKEND_URL}/workspace/content?path=${encodeURIComponent(file.path)}`, { method: "DELETE" });
    setArtifactFiles((prev) => prev.filter((f) => f.path !== file.path));
    if (artifactModal?.path === file.path) setArtifactModal(null);
  };

  const openArtifactModal = async (file: { path: string; name: string }) => {
    const ext = file.name.split(".").pop()?.toLowerCase() ?? "";
    const isMedia = ["png", "jpg", "jpeg", "gif", "webp", "bmp", "ico", "pdf"].includes(ext);
    if (isMedia) {
      setArtifactModal({ ...file, content: "" });
      return;
    }
    try {
      const res = await fetch(`${BACKEND_URL}/workspace/content?path=${encodeURIComponent(file.path)}`);
      const text = await res.text();
      setArtifactModal({ ...file, content: text });
    } catch {
      setArtifactModal({ ...file, content: "Failed to load file." });
    }
  };

  /* ── Sandbox ── */
  const loadSandbox = async () => {
    if (showSandbox) { setShowSandbox(false); return; }
    try {
      const res = await fetch(`${BACKEND_URL}/workspace`);
      const data = await res.json();
      setSandboxFiles(data.files ?? []);
    } catch {
      setSandboxFiles([]);
    }
    setShowSandbox(true);
  };

  const openSandboxFile = async (file: { path: string; name: string }) => {
    const ext = file.name.split(".").pop()?.toLowerCase() ?? "";
    const isMedia = ["png","jpg","jpeg","gif","webp","bmp","ico","pdf"].includes(ext);
    if (isMedia) {
      setSandboxModal({ kind: "file", ...file, content: "", isEditing: false, editContent: "" });
      return;
    }
    try {
      const res = await fetch(`${BACKEND_URL}/workspace/content?path=${encodeURIComponent(file.path)}`);
      const text = await res.text();
      setSandboxModal({ kind: "file", ...file, content: text, isEditing: false, editContent: text });
    } catch {
      setSandboxModal({ kind: "file", ...file, content: "Failed to load file.", isEditing: false, editContent: "" });
    }
  };

  const openSandboxArtifact = (artifact: Artifact) => {
    setSandboxModal({ kind: "artifact", id: artifact.id, artifact_type: artifact.artifact_type, title: artifact.title, content: artifact.content });
  };

  const deleteSandboxFile = async (e: React.MouseEvent, file: { path: string; name: string }) => {
    e.stopPropagation();
    await fetch(`${BACKEND_URL}/workspace/content?path=${encodeURIComponent(file.path)}`, { method: "DELETE" });
    setSandboxFiles((prev) => prev.filter((f) => f.path !== file.path));
    setArtifactFiles((prev) => prev.filter((f) => f.path !== file.path));
    if (sandboxModal?.kind === "file" && sandboxModal.path === file.path) setSandboxModal(null);
    if (artifactModal?.path === file.path) setArtifactModal(null);
  };

  const saveEditedFile = async () => {
    if (!sandboxModal || sandboxModal.kind !== "file") return;
    const { path, editContent } = sandboxModal;
    await fetch(`${BACKEND_URL}/workspace/content?path=${encodeURIComponent(path)}`, {
      method: "PUT",
      body: editContent,
      headers: { "Content-Type": "text/plain" },
    });
    setSandboxModal((prev) => prev?.kind === "file" ? { ...prev, content: editContent, isEditing: false } : prev);
  };

  /* ── New chat ── */
  const handleNewChat = () => {
    setMessages([]);
    setThreadId(null);
    setHasInterrupt(false);
    setShowHistory(false);
    setThreadHistory([]);
    messageQueueRef.current = [];
    setQueuedCount(0);
    localStorage.removeItem(THREAD_KEY);
  };

  /* ── Render ─────────────────────────────────────────────────── */

  const showOverview = messages.length === 0;
  const chatArtifacts = messages.flatMap((m) => m.artifacts ?? []).filter((a) => !a.isStreaming && !!a.content);

  return (
    <><div className="flex flex-col h-screen" style={{ background: "var(--bg)" }}>
      {/* ── Header ── */}
      <header
        className="header-accent relative flex items-center justify-between px-5 py-3 shrink-0"
        style={{ borderBottom: "1px solid var(--border)", background: "var(--surface)" }}
      >
        <div className="flex items-center gap-2.5">
          <div
            className="w-6 h-6 rounded-md flex items-center justify-center text-xs font-bold shrink-0"
            style={{ background: "var(--accent)", color: "#07080B", fontFamily: "var(--font-display)" }}
          >
            N
          </div>
          <span
            className="font-bold text-sm tracking-wide hidden sm:block"
            style={{ color: "var(--text)", fontFamily: "var(--font-display)", letterSpacing: "0.1em" }}
          >
            NEXUS
          </span>
          <span
            className="text-[13px] tracking-widest uppercase hidden md:block"
            style={{ color: "var(--text-muted)", fontFamily: "var(--font-display)" }}
          >
            General Purpose Assistant
          </span>
        </div>
        <div className="flex items-center gap-1.5">
          <button
            onClick={loadArtifacts}
            title="View workspace artifacts"
            className={`btn-ghost ${showArtifacts ? "active" : ""}`}
          >
            Artifacts
          </button>
          <button
            onClick={loadSandbox}
            title="Sandbox — workspace files and chat artifacts"
            className="btn-ghost"
            style={showSandbox ? { color: "var(--teal)", borderColor: "rgba(59,157,173,0.4)", background: "var(--teal-dim)" } : {}}
          >
            Sandbox
          </button>
          {threadId && (
            <button
              onClick={loadHistory}
              title="Time travel — view checkpoint history"
              className="btn-ghost"
            >
              History
            </button>
          )}
          <button
            onClick={handleNewChat}
            className="btn-ghost"
          >
            New chat
          </button>
        </div>
      </header>

      {/* ── Body ── */}
      <div className="flex flex-1 overflow-hidden">
        {/* ── Artifacts panel ── */}
        {showArtifacts && (
          <aside
            className="w-60 shrink-0 flex flex-col animate-fade-in"
            style={{ borderRight: "1px solid var(--border)", background: "var(--surface)" }}
          >
            <div
              className="flex items-center justify-between px-4 py-3"
              style={{ borderBottom: "1px solid var(--border)" }}
            >
              <span
                className="text-[13px] font-bold uppercase tracking-widest"
                style={{ color: "var(--text-muted)", fontFamily: "var(--font-display)" }}
              >
                Artifacts
              </span>
              <button
                onClick={() => setShowArtifacts(false)}
                className="text-sm leading-none transition-colors w-5 h-5 flex items-center justify-center rounded"
                style={{ color: "var(--text-muted)" }}
                onMouseEnter={e => (e.currentTarget.style.color = "var(--text)")}
                onMouseLeave={e => (e.currentTarget.style.color = "var(--text-muted)")}
              >
                ✕
              </button>
            </div>
            <div className="flex-1 overflow-y-auto py-1">
              {artifactFiles.length === 0 ? (
                <p className="text-xs px-4 py-3" style={{ color: "var(--text-muted)" }}>No artifacts found.</p>
              ) : (
                artifactFiles.map((file) => {
                  const ext = file.name.split(".").pop()?.toLowerCase() ?? "";
                  const icon =
                    ext === "svg" || ["png","jpg","jpeg","gif","webp","bmp","ico"].includes(ext) ? "🖼"
                    : ext === "html" || ext === "htm" ? "🌐"
                    : ext === "pdf" ? "📄"
                    : ext === "json" ? "{ }"
                    : ext === "csv" ? "📊"
                    : ["py","js","ts","tsx","jsx","sh","bash","css","scss"].includes(ext) ? "💻"
                    : ext === "md" ? "📝"
                    : "📄";
                  return (
                    <div
                      key={file.path}
                      className="flex items-center px-4 py-2.5 transition-colors cursor-pointer group"
                      style={{ borderBottom: "1px solid var(--border)" }}
                      onClick={() => openArtifactModal(file)}
                      onMouseEnter={e => (e.currentTarget.style.background = "var(--surface-hover)")}
                      onMouseLeave={e => (e.currentTarget.style.background = "transparent")}
                    >
                      <span className="text-sm shrink-0 mr-2">{icon}</span>
                      <div className="min-w-0 flex-1">
                        <div
                          className="text-xs font-medium truncate transition-colors"
                          style={{ color: "var(--text-secondary)", fontFamily: "var(--font-body)" }}
                        >
                          {file.name}
                        </div>
                        <div
                          className="text-[12px] mt-0.5 uppercase tracking-widest"
                          style={{ color: "var(--text-muted)", fontFamily: "var(--font-display)" }}
                        >
                          {ext || "file"}
                        </div>
                      </div>
                      <div className="flex items-center gap-1.5 ml-2 shrink-0">
                        <span className="text-xs" style={{ color: "var(--text-muted)" }}>↗</span>
                        <button
                          onClick={(e) => deleteArtifact(e, file)}
                          title="Delete artifact"
                          className="opacity-0 group-hover:opacity-100 transition-all text-xs w-5 h-5 flex items-center justify-center rounded"
                          style={{ color: "var(--text-muted)" }}
                          onMouseEnter={e => (e.currentTarget.style.color = "var(--red)")}
                          onMouseLeave={e => (e.currentTarget.style.color = "var(--text-muted)")}
                        >
                          ✕
                        </button>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </aside>
        )}

        {/* ── Sandbox panel ── */}
        {showSandbox && (
          <aside
            className="w-64 shrink-0 flex flex-col animate-fade-in"
            style={{ borderRight: "1px solid var(--border)", background: "var(--surface)" }}
          >
            <div
              className="flex items-center justify-between px-4 py-3"
              style={{ borderBottom: "1px solid var(--border)" }}
            >
              <span
                className="text-[13px] font-bold uppercase tracking-widest"
                style={{ color: "var(--text-muted)", fontFamily: "var(--font-display)" }}
              >
                Sandbox
              </span>
              <div className="flex items-center gap-2">
                <button
                  onClick={handleSandboxPull}
                  title="Pull latest files from sandbox to local"
                  className="text-[11px] px-2 py-0.5 rounded transition-colors"
                  style={{ color: "var(--accent)", border: "1px solid rgba(232,151,58,0.35)", fontFamily: "var(--font-display)" }}
                  onMouseEnter={e => { (e.currentTarget as HTMLElement).style.background = "var(--accent-dim)"; }}
                  onMouseLeave={e => { (e.currentTarget as HTMLElement).style.background = "transparent"; }}
                >
                  Pull
                </button>
                <button
                  onClick={() => sandboxUploadRef.current?.click()}
                  title="Upload files to sandbox"
                  className="text-[11px] px-2 py-0.5 rounded transition-colors"
                  style={{ color: "var(--teal)", border: "1px solid rgba(59,157,173,0.35)", fontFamily: "var(--font-display)" }}
                  onMouseEnter={e => { (e.currentTarget as HTMLElement).style.background = "var(--teal-dim)"; }}
                  onMouseLeave={e => { (e.currentTarget as HTMLElement).style.background = "transparent"; }}
                >
                  Upload
                </button>
                <input
                  ref={sandboxUploadRef}
                  type="file"
                  multiple
                  className="hidden"
                  onChange={handleSandboxUpload}
                />
                <button
                  onClick={async () => {
                    try {
                      const res = await fetch(`${BACKEND_URL}/workspace`);
                      const data = await res.json();
                      setSandboxFiles(data.files ?? []);
                    } catch { /* ignore */ }
                  }}
                  title="Refresh workspace files"
                  className="text-sm leading-none transition-colors"
                  style={{ color: "var(--text-muted)" }}
                  onMouseEnter={e => (e.currentTarget.style.color = "var(--text)")}
                  onMouseLeave={e => (e.currentTarget.style.color = "var(--text-muted)")}
                >
                  ↻
                </button>
                <button
                  onClick={() => setShowSandbox(false)}
                  className="text-sm leading-none transition-colors"
                  style={{ color: "var(--text-muted)" }}
                  onMouseEnter={e => (e.currentTarget.style.color = "var(--text)")}
                  onMouseLeave={e => (e.currentTarget.style.color = "var(--text-muted)")}
                >
                  ✕
                </button>
              </div>
            </div>
            <div className="flex-1 overflow-y-auto">
              {chatArtifacts.length > 0 && (
                <>
                  <div
                    className="px-4 py-2 text-[12px] uppercase tracking-widest"
                    style={{
                      color: "var(--text-muted)",
                      borderBottom: "1px solid var(--border)",
                      background: "var(--surface-elevated)",
                      fontFamily: "var(--font-display)",
                    }}
                  >
                    Chat Artifacts
                  </div>
                  {chatArtifacts.map((artifact) => (
                    <div
                      key={artifact.id}
                      className="flex items-center px-4 py-2.5 transition-colors cursor-pointer"
                      style={{ borderBottom: "1px solid var(--border)" }}
                      onClick={() => openSandboxArtifact(artifact)}
                      onMouseEnter={e => (e.currentTarget.style.background = "var(--surface-hover)")}
                      onMouseLeave={e => (e.currentTarget.style.background = "transparent")}
                    >
                      <span className="text-sm shrink-0 mr-2">
                        {artifact.artifact_type === "html" ? "🌐" : "🖼"}
                      </span>
                      <div className="min-w-0 flex-1">
                        <div className="text-xs font-medium truncate" style={{ color: "var(--text-secondary)" }}>
                          {artifact.title ?? `${artifact.artifact_type.toUpperCase()} Artifact`}
                        </div>
                        <div
                          className="text-[12px] mt-0.5 uppercase tracking-widest"
                          style={{ color: "var(--text-muted)", fontFamily: "var(--font-display)" }}
                        >
                          {artifact.artifact_type}
                        </div>
                      </div>
                      <span className="text-xs shrink-0 ml-2" style={{ color: "var(--text-muted)" }}>↗</span>
                    </div>
                  ))}
                </>
              )}
              {sandboxFiles.length > 0 && (
                <>
                  <div
                    className="px-4 py-2 text-[12px] uppercase tracking-widest"
                    style={{
                      color: "var(--text-muted)",
                      borderBottom: "1px solid var(--border)",
                      background: "var(--surface-elevated)",
                      fontFamily: "var(--font-display)",
                    }}
                  >
                    Workspace Files
                  </div>
                  {sandboxFiles.map((file) => {
                    const ext = file.name.split(".").pop()?.toLowerCase() ?? "";
                    const icon =
                      ext === "svg" || ["png","jpg","jpeg","gif","webp","bmp","ico"].includes(ext) ? "🖼"
                      : ext === "html" || ext === "htm" ? "🌐"
                      : ext === "pdf" ? "📄"
                      : ext === "json" ? "{ }"
                      : ext === "csv" ? "📊"
                      : ["py","js","ts","tsx","jsx","sh","bash","css","scss"].includes(ext) ? "💻"
                      : ext === "md" ? "📝"
                      : "📄";
                    return (
                      <div
                        key={file.path}
                        className="flex items-center px-4 py-2.5 transition-colors cursor-pointer group"
                        style={{ borderBottom: "1px solid var(--border)" }}
                        onClick={() => openSandboxFile(file)}
                        onMouseEnter={e => (e.currentTarget.style.background = "var(--surface-hover)")}
                        onMouseLeave={e => (e.currentTarget.style.background = "transparent")}
                      >
                        <span className="text-sm shrink-0 mr-2">{icon}</span>
                        <div className="min-w-0 flex-1">
                          <div className="text-xs font-medium truncate" style={{ color: "var(--text-secondary)" }}>
                            {file.name}
                          </div>
                          <div
                            className="text-[12px] mt-0.5 uppercase tracking-widest"
                            style={{ color: "var(--text-muted)", fontFamily: "var(--font-display)" }}
                          >
                            {ext || "file"}
                          </div>
                        </div>
                        <div className="flex items-center gap-1.5 ml-2 shrink-0">
                          <span className="text-xs" style={{ color: "var(--text-muted)" }}>↗</span>
                          <button
                            onClick={(e) => deleteSandboxFile(e, file)}
                            title="Delete file"
                            className="opacity-0 group-hover:opacity-100 transition-all text-xs w-5 h-5 flex items-center justify-center rounded"
                            style={{ color: "var(--text-muted)" }}
                            onMouseEnter={e => (e.currentTarget.style.color = "var(--red)")}
                            onMouseLeave={e => (e.currentTarget.style.color = "var(--text-muted)")}
                          >
                            ✕
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </>
              )}
              {chatArtifacts.length === 0 && sandboxFiles.length === 0 && (
                <p className="text-xs px-4 py-3" style={{ color: "var(--text-muted)" }}>Sandbox is empty.</p>
              )}
            </div>
          </aside>
        )}

        {/* ── Time travel history sidebar ── */}
        {showHistory && (
          <aside
            className="w-56 shrink-0 flex flex-col animate-fade-in"
            style={{ borderRight: "1px solid var(--border)", background: "var(--surface)" }}
          >
            <div
              className="flex items-center justify-between px-4 py-3"
              style={{ borderBottom: "1px solid var(--border)" }}
            >
              <span
                className="text-[13px] font-bold uppercase tracking-widest"
                style={{ color: "var(--text-muted)", fontFamily: "var(--font-display)" }}
              >
                Checkpoints
              </span>
              <button
                onClick={() => setShowHistory(false)}
                className="text-sm leading-none transition-colors"
                style={{ color: "var(--text-muted)" }}
                onMouseEnter={e => (e.currentTarget.style.color = "var(--text)")}
                onMouseLeave={e => (e.currentTarget.style.color = "var(--text-muted)")}
              >
                ✕
              </button>
            </div>
            <div className="flex-1 overflow-y-auto py-1">
              {threadHistory.length === 0 ? (
                <p className="text-xs px-4 py-3" style={{ color: "var(--text-muted)" }}>
                  No checkpoints found.
                </p>
              ) : (
                threadHistory.map((entry, i) => (
                  <button
                    key={entry.checkpointId}
                    onClick={() => handleTimeTravel(entry.checkpointId)}
                    className="w-full text-left px-4 py-2.5 transition-colors"
                    style={{ borderBottom: "1px solid var(--border)" }}
                    onMouseEnter={e => (e.currentTarget.style.background = "var(--surface-hover)")}
                    onMouseLeave={e => (e.currentTarget.style.background = "transparent")}
                  >
                    <div
                      className="text-xs font-semibold"
                      style={{ color: "var(--text-secondary)", fontFamily: "var(--font-display)" }}
                    >
                      Step {threadHistory.length - i}
                    </div>
                    <div className="text-[13px] mt-0.5" style={{ color: "var(--text-muted)" }}>
                      {entry.messageCount} msg{entry.messageCount !== 1 ? "s" : ""}
                    </div>
                    {entry.next.length > 0 && (
                      <div
                        className="text-[13px] mt-0.5"
                        style={{ color: "var(--accent)" }}
                      >
                        → {entry.next.join(", ")}
                      </div>
                    )}
                  </button>
                ))
              )}
            </div>
          </aside>
        )}

        {/* ── Main chat column ── */}
        <div className="flex flex-col flex-1 overflow-hidden" style={{ background: "var(--bg)" }}>
          {/* Messages */}
          <div className="flex-1 overflow-y-auto py-4">
            {showOverview ? (
              /* ── Overview / empty state ── */
              <div className="flex flex-col items-center justify-center h-full gap-5 px-6">
                {/* Logo mark */}
                <div className="animate-fade-up" style={{ animationDelay: "0s" }}>
                  <div
                    className="w-14 h-14 rounded-2xl flex items-center justify-center text-2xl font-bold"
                    style={{
                      background: "var(--accent-dim)",
                      border: "1px solid rgba(232,151,58,0.2)",
                      color: "var(--accent)",
                      fontFamily: "var(--font-display)",
                    }}
                  >
                    N
                  </div>
                </div>

                {/* Title */}
                <div
                  className="text-center animate-fade-up"
                  style={{ animationDelay: "0.06s" }}
                >
                  <h1
                    className="text-2xl font-bold tracking-wider mb-1"
                    style={{ color: "var(--text)", fontFamily: "var(--font-display)" }}
                  >
                    NEXUS
                  </h1>
                  <p
                    className="text-xs tracking-widest uppercase"
                    style={{ color: "var(--text-muted)", fontFamily: "var(--font-display)" }}
                  >
                    General Purpose Assistant
                  </p>
                </div>

                {/* Tagline */}
                <p
                  className="text-center leading-relaxed animate-fade-up"
                  style={{ color: "var(--text-secondary)", animationDelay: "0.1s", fontSize: "15px" }}
                >
                  Multi-agent AI with web search, code execution,
                  deep research &amp; writing capabilities.
                </p>

                {/* Capability cards */}
                <div className="grid grid-cols-2 gap-2 w-full max-w-xs mt-1">
                  {[
                    {
                      label: "Web Search",
                      hint: "Search for current info",
                      icon: "⊕",
                      prompt: "Search the web for the latest AI news",
                    },
                    {
                      label: "Run Code",
                      hint: "Write & execute Python",
                      icon: "◧",
                      prompt: "Write and run a Python script that prints a Fibonacci sequence",
                    },
                    {
                      label: "Research",
                      hint: "Deep research with citations",
                      icon: "◈",
                      prompt: "Research the history of large language models",
                    },
                    {
                      label: "Writing",
                      hint: "Drafts, emails, reports",
                      icon: "✦",
                      prompt: "Write a professional email introducing our product",
                    },
                  ].map((cap) => (
                    <button
                      key={cap.label}
                      onClick={() => {
                        setInput(cap.prompt);
                        textareaRef.current?.focus();
                      }}
                      className="cap-card text-left p-3 rounded-xl transition-all animate-fade-up"
                      style={{
                        border: "1px solid var(--border)",
                        background: "var(--surface)",
                      }}
                      onMouseEnter={e => {
                        (e.currentTarget as HTMLElement).style.borderColor = "rgba(232,151,58,0.3)";
                        (e.currentTarget as HTMLElement).style.background = "var(--surface-elevated)";
                      }}
                      onMouseLeave={e => {
                        (e.currentTarget as HTMLElement).style.borderColor = "var(--border)";
                        (e.currentTarget as HTMLElement).style.background = "var(--surface)";
                      }}
                    >
                      <div className="flex items-center gap-1.5 mb-1">
                        <span style={{ color: "var(--accent)", fontSize: "14px" }}>{cap.icon}</span>
                        <div
                          className="text-xs font-semibold"
                          style={{ color: "var(--text)", fontFamily: "var(--font-display)" }}
                        >
                          {cap.label}
                        </div>
                      </div>
                      <div
                        className="text-[13px]"
                        style={{ color: "var(--text-muted)" }}
                      >
                        {cap.hint}
                      </div>
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <div className="max-w-3xl mx-auto w-full">
                {messages.map((msg) => (
                  <MessageBubble
                    key={msg.id}
                    message={msg}
                    onEdit={
                      msg.role === "user" && !isStreaming
                        ? (newContent) => handleEdit(msg.id, newContent)
                        : undefined
                    }
                    onRegenerate={
                      msg.role === "assistant" && !isStreaming
                        ? () => handleRegenerate(msg.id)
                        : undefined
                    }
                    onInterruptDecision={
                      msg.interrupt ? handleInterruptDecision : undefined
                    }
                  />
                ))}
              </div>
            )}
            <div ref={bottomRef} />
          </div>

          {/* ── Input bar ── */}
          <div
            className="px-4 py-4 shrink-0"
            style={{ borderTop: "1px solid var(--border)", background: "var(--surface)" }}
          >
            <div className="max-w-3xl mx-auto">
              {/* Queue indicator */}
              {queuedCount > 0 && (
                <div
                  className="text-[13px] mb-2 ml-1"
                  style={{ color: "var(--text-muted)", fontFamily: "var(--font-display)" }}
                >
                  {queuedCount} message{queuedCount > 1 ? "s" : ""} queued
                </div>
              )}

              <div
                className="rounded-2xl transition-all"
                style={{
                  background: "var(--surface-elevated)",
                  border: hasInterrupt
                    ? "1px solid rgba(200,152,48,0.4)"
                    : "1px solid var(--border-bright)",
                  boxShadow: "0 0 0 0 transparent",
                  opacity: hasInterrupt ? 0.65 : 1,
                }}
              >
                {/* Attached file chips */}
                {attachedFiles.length > 0 && (
                  <div className="flex flex-wrap gap-1.5 px-4 pt-2.5 pb-1">
                    {attachedFiles.map((f, i) => (
                      <div
                        key={i}
                        className="flex items-center gap-1 px-2 py-0.5 rounded-full text-xs"
                        style={{
                          background: "var(--surface-hover)",
                          border: "1px solid var(--border-bright)",
                          color: "var(--text-secondary)",
                        }}
                      >
                        <span style={{ fontFamily: "var(--font-mono)" }}>{f.name}</span>
                        <button
                          onClick={() => setAttachedFiles((prev) => prev.filter((_, j) => j !== i))}
                          style={{ color: "var(--text-muted)", lineHeight: 1 }}
                          onMouseEnter={e => (e.currentTarget.style.color = "var(--red)")}
                          onMouseLeave={e => (e.currentTarget.style.color = "var(--text-muted)")}
                        >
                          ✕
                        </button>
                      </div>
                    ))}
                  </div>
                )}
                <div className="flex items-end gap-2 px-4 py-2.5" onFocus={() => {}}>
                {/* Paperclip / attach button */}
                <button
                  onClick={() => chatFileInputRef.current?.click()}
                  disabled={hasInterrupt}
                  title="Attach files"
                  className="flex-shrink-0 w-7 h-7 flex items-center justify-center rounded-lg transition-colors mb-0.5"
                  style={{ color: "var(--text-muted)" }}
                  onMouseEnter={e => { if (!hasInterrupt) (e.currentTarget as HTMLElement).style.color = "var(--text)"; }}
                  onMouseLeave={e => { (e.currentTarget as HTMLElement).style.color = "var(--text-muted)"; }}
                >
                  <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                    <path strokeLinecap="round" strokeLinejoin="round" d="M15.172 7l-6.586 6.586a2 2 0 102.828 2.828l6.414-6.586a4 4 0 00-5.656-5.656l-6.415 6.585a6 6 0 108.486 8.486L20.5 13" />
                  </svg>
                </button>
                <input
                  ref={chatFileInputRef}
                  type="file"
                  multiple
                  className="hidden"
                  onChange={handleChatFileSelect}
                />
                <textarea
                  ref={textareaRef}
                  value={input}
                  onChange={handleInputChange}
                  onKeyDown={handleKeyDown}
                  placeholder={
                    hasInterrupt
                      ? "Waiting for approval…"
                      : "Message Nexus… (Enter to send, Shift+Enter for newline)"
                  }
                  rows={1}
                  disabled={hasInterrupt}
                  className="flex-1 bg-transparent resize-none outline-none py-1 min-h-[28px] max-h-[160px] disabled:cursor-not-allowed"
                  style={{
                    color: "var(--text)",
                    fontFamily: "var(--font-body)",
                    caretColor: "var(--accent)",
                    fontSize: "15px",
                  }}
                  onFocus={e => {
                    const parent = e.currentTarget.parentElement?.parentElement;
                    if (parent) {
                      parent.style.borderColor = "rgba(232,151,58,0.5)";
                      parent.style.boxShadow = "0 0 0 3px rgba(232,151,58,0.06)";
                    }
                  }}
                  onBlur={e => {
                    const parent = e.currentTarget.parentElement?.parentElement;
                    if (parent) {
                      parent.style.borderColor = "var(--border-bright)";
                      parent.style.boxShadow = "0 0 0 0 transparent";
                    }
                  }}
                />
                <button
                  onClick={() => void handleSend()}
                  disabled={(!input.trim() && attachedFiles.length === 0) || hasInterrupt}
                  className="flex-shrink-0 w-8 h-8 rounded-xl flex items-center justify-center transition-all mb-0.5"
                  style={{
                    background: (!input.trim() && attachedFiles.length === 0) || hasInterrupt ? "var(--border-bright)" : "var(--accent)",
                    cursor: (!input.trim() && attachedFiles.length === 0) || hasInterrupt ? "not-allowed" : "pointer",
                  }}
                  aria-label="Send"
                  onMouseEnter={e => {
                    if ((input.trim() || attachedFiles.length > 0) && !hasInterrupt) {
                      (e.currentTarget as HTMLElement).style.background = "var(--accent-bright)";
                    }
                  }}
                  onMouseLeave={e => {
                    if ((input.trim() || attachedFiles.length > 0) && !hasInterrupt) {
                      (e.currentTarget as HTMLElement).style.background = "var(--accent)";
                    }
                  }}
                >
                  {isStreaming && !hasInterrupt ? (
                    <span
                      className="w-3 h-3 rounded-full border-2"
                      style={{
                        borderColor: "rgba(7,8,11,0.3)",
                        borderTopColor: "#07080B",
                        animation: "spinSlow 0.7s linear infinite",
                      }}
                    />
                  ) : (
                    <svg
                      className="w-4 h-4"
                      style={{ color: (!input.trim() && attachedFiles.length === 0) || hasInterrupt ? "var(--text-muted)" : "#07080B" }}
                      fill="none"
                      viewBox="0 0 24 24"
                      stroke="currentColor"
                      strokeWidth={2.5}
                    >
                      <path strokeLinecap="round" strokeLinejoin="round" d="M5 12h14M12 5l7 7-7 7" />
                    </svg>
                  )}
                </button>
                </div>{/* end inner flex row */}
              </div>{/* end input wrapper */}

              {threadId && (
                <p
                  className="text-[13px] mt-1.5 ml-1 truncate"
                  style={{ color: "var(--text-muted)", fontFamily: "var(--font-mono)" }}
                >
                  {threadId}
                </p>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>

    {/* ── Artifact modal ── */}
    {artifactModal && (() => {
      const ext = artifactModal.name.split(".").pop()?.toLowerCase() ?? "";
      const fileUrl = `${BACKEND_URL}/workspace/content?path=${encodeURIComponent(artifactModal.path)}`;
      const isImage = ["png","jpg","jpeg","gif","webp","bmp","ico"].includes(ext);
      const isPdf = ext === "pdf";
      const isSvg = ext === "svg";
      const isHtml = ext === "html" || ext === "htm";
      const isJson = ext === "json";

      let formattedContent = artifactModal.content;
      if (isJson) {
        try { formattedContent = JSON.stringify(JSON.parse(artifactModal.content), null, 2); } catch { /* leave as-is */ }
      }

      return (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center backdrop-blur-sm"
          style={{ background: "rgba(7,8,11,0.88)" }}
          onClick={(e) => { if (e.target === e.currentTarget) setArtifactModal(null); }}
        >
          <div
            className="relative flex flex-col rounded-2xl shadow-2xl w-[92vw] h-[88vh] max-w-6xl overflow-hidden animate-fade-up"
            style={{ background: "var(--surface)", border: "1px solid var(--border-bright)" }}
          >
            <div
              className="flex items-center justify-between px-5 py-3 shrink-0"
              style={{ borderBottom: "1px solid var(--border)" }}
            >
              <div className="flex items-center gap-3 min-w-0">
                <span
                  className="text-sm font-semibold truncate"
                  style={{ color: "var(--text)", fontFamily: "var(--font-display)" }}
                >
                  {artifactModal.name}
                </span>
                <span
                  className="text-[12px] uppercase tracking-widest px-2 py-0.5 rounded-full shrink-0"
                  style={{
                    color: "var(--text-muted)",
                    border: "1px solid var(--border-bright)",
                    fontFamily: "var(--font-display)",
                  }}
                >
                  {ext || "file"}
                </span>
              </div>
              <div className="flex items-center gap-2 shrink-0 ml-4">
                <a
                  href={fileUrl}
                  download={artifactModal.name}
                  className="btn-ghost"
                >
                  Download
                </a>
                <button
                  onClick={(e) => deleteArtifact(e, { path: artifactModal.path, name: artifactModal.name })}
                  className="btn-ghost"
                  style={{ color: "var(--text-muted)" }}
                  onMouseEnter={e => {
                    (e.currentTarget as HTMLElement).style.color = "var(--red)";
                    (e.currentTarget as HTMLElement).style.borderColor = "rgba(192,90,72,0.4)";
                  }}
                  onMouseLeave={e => {
                    (e.currentTarget as HTMLElement).style.color = "var(--text-muted)";
                    (e.currentTarget as HTMLElement).style.borderColor = "var(--border)";
                  }}
                >
                  Delete
                </button>
                <button
                  onClick={() => setArtifactModal(null)}
                  className="text-lg leading-none transition-colors w-8 h-8 flex items-center justify-center rounded-lg"
                  style={{ color: "var(--text-muted)" }}
                  onMouseEnter={e => {
                    (e.currentTarget as HTMLElement).style.color = "var(--text)";
                    (e.currentTarget as HTMLElement).style.background = "var(--surface-hover)";
                  }}
                  onMouseLeave={e => {
                    (e.currentTarget as HTMLElement).style.color = "var(--text-muted)";
                    (e.currentTarget as HTMLElement).style.background = "transparent";
                  }}
                >
                  ✕
                </button>
              </div>
            </div>

            <div className="flex-1 overflow-hidden">
              {isImage ? (
                <div
                  className="w-full h-full flex items-center justify-center p-8 overflow-auto"
                  style={{ background: "var(--bg)" }}
                >
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={fileUrl} alt={artifactModal.name} className="max-w-full max-h-full object-contain rounded-lg" />
                </div>
              ) : isPdf ? (
                <iframe src={fileUrl} className="w-full h-full border-0" title={artifactModal.name} />
              ) : isSvg ? (
                <div
                  className="w-full h-full flex items-center justify-center p-8 overflow-auto"
                  style={{ background: "var(--bg)" }}
                  dangerouslySetInnerHTML={{ __html: artifactModal.content }}
                />
              ) : isHtml ? (
                <iframe
                  srcDoc={artifactModal.content}
                  sandbox="allow-scripts allow-forms allow-pointer-lock"
                  className="w-full h-full border-0"
                  title={artifactModal.name}
                />
              ) : (
                <div className="w-full h-full overflow-auto" style={{ background: "#272822" }}>
                  <SyntaxHighlighter
                    language={EXT_TO_LANG[ext] ?? "text"}
                    style={okaidia}
                    customStyle={{
                      margin: 0,
                      borderRadius: 0,
                      border: "none",
                      minHeight: "100%",
                      fontSize: "0.8125rem",
                      lineHeight: "1.65",
                      padding: "1.25rem 1.5rem",
                    }}
                    codeTagProps={{ style: { fontFamily: "var(--font-mono)" } }}
                    wrapLongLines={false}
                  >
                    {formattedContent}
                  </SyntaxHighlighter>
                </div>
              )}
            </div>
          </div>
        </div>
      );
    })()}

    {/* ── Sandbox modal ── */}
    {sandboxModal && (() => {
      const isArtifact = sandboxModal.kind === "artifact";
      const isFile = sandboxModal.kind === "file";
      const fileModal = isFile ? sandboxModal : null;

      const name = isArtifact
        ? (sandboxModal.title ?? `${sandboxModal.artifact_type.toUpperCase()} Artifact`)
        : sandboxModal.name;

      const ext = fileModal ? fileModal.name.split(".").pop()?.toLowerCase() ?? "" : "";
      const fileUrl = fileModal ? `${BACKEND_URL}/workspace/content?path=${encodeURIComponent(fileModal.path)}` : "";
      const isImage = ["png","jpg","jpeg","gif","webp","bmp","ico"].includes(ext);
      const isPdf = ext === "pdf";

      const isSvg = isArtifact ? sandboxModal.artifact_type === "svg" : ext === "svg";
      const isHtml = isArtifact ? sandboxModal.artifact_type === "html" : ext === "html" || ext === "htm";
      const isJson = isFile && ext === "json";
      const canEdit = isFile && !isImage && !isPdf;

      let displayContent = sandboxModal.content;
      if (isJson && isFile) {
        try { displayContent = JSON.stringify(JSON.parse(sandboxModal.content), null, 2); } catch { /* leave as-is */ }
      }

      const isEditing = fileModal?.isEditing ?? false;

      return (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center backdrop-blur-sm"
          style={{ background: "rgba(7,8,11,0.88)" }}
          onClick={(e) => { if (e.target === e.currentTarget) setSandboxModal(null); }}
        >
          <div
            className="relative flex flex-col rounded-2xl shadow-2xl w-[92vw] h-[88vh] max-w-6xl overflow-hidden animate-fade-up"
            style={{ background: "var(--surface)", border: "1px solid var(--border-bright)" }}
          >
            <div
              className="flex items-center justify-between px-5 py-3 shrink-0"
              style={{ borderBottom: "1px solid var(--border)" }}
            >
              <div className="flex items-center gap-3 min-w-0">
                <span
                  className="text-sm font-semibold truncate"
                  style={{ color: "var(--text)", fontFamily: "var(--font-display)" }}
                >
                  {name}
                </span>
                <span
                  className="text-[12px] uppercase tracking-widest px-2 py-0.5 rounded-full shrink-0"
                  style={{
                    color: "var(--text-muted)",
                    border: "1px solid var(--border-bright)",
                    fontFamily: "var(--font-display)",
                  }}
                >
                  {isArtifact ? sandboxModal.artifact_type : (ext || "file")}
                </span>
                {isEditing && (
                  <span
                    className="text-[12px] px-2 py-0.5 rounded-full shrink-0"
                    style={{
                      color: "var(--yellow)",
                      border: "1px solid rgba(200,152,48,0.3)",
                      fontFamily: "var(--font-display)",
                    }}
                  >
                    editing
                  </span>
                )}
              </div>
              <div className="flex items-center gap-2 shrink-0 ml-4">
                {isFile && (
                  <a href={fileUrl} download={fileModal!.name} className="btn-ghost">Download</a>
                )}
                {canEdit && !isEditing && (
                  <button
                    onClick={() => setSandboxModal((prev) => prev?.kind === "file" ? { ...prev, isEditing: true, editContent: prev.content } : prev)}
                    className="btn-ghost"
                    onMouseEnter={e => {
                      (e.currentTarget as HTMLElement).style.color = "var(--accent)";
                      (e.currentTarget as HTMLElement).style.borderColor = "rgba(232,151,58,0.35)";
                    }}
                    onMouseLeave={e => {
                      (e.currentTarget as HTMLElement).style.color = "var(--text-muted)";
                      (e.currentTarget as HTMLElement).style.borderColor = "var(--border)";
                    }}
                  >
                    Edit
                  </button>
                )}
                {canEdit && isEditing && (
                  <>
                    <button
                      onClick={saveEditedFile}
                      className="btn-ghost"
                      style={{ color: "var(--green)", borderColor: "rgba(64,168,112,0.35)" }}
                    >
                      Save
                    </button>
                    <button
                      onClick={() => setSandboxModal((prev) => prev?.kind === "file" ? { ...prev, isEditing: false } : prev)}
                      className="btn-ghost"
                    >
                      Cancel
                    </button>
                  </>
                )}
                {isFile && (
                  <button
                    className="btn-ghost"
                    onClick={(e) => deleteSandboxFile(e, { path: fileModal!.path, name: fileModal!.name })}
                    onMouseEnter={e => {
                      (e.currentTarget as HTMLElement).style.color = "var(--red)";
                      (e.currentTarget as HTMLElement).style.borderColor = "rgba(192,90,72,0.4)";
                    }}
                    onMouseLeave={e => {
                      (e.currentTarget as HTMLElement).style.color = "var(--text-muted)";
                      (e.currentTarget as HTMLElement).style.borderColor = "var(--border)";
                    }}
                  >
                    Delete
                  </button>
                )}
                <button
                  onClick={() => setSandboxModal(null)}
                  className="text-lg leading-none transition-colors w-8 h-8 flex items-center justify-center rounded-lg"
                  style={{ color: "var(--text-muted)" }}
                  onMouseEnter={e => {
                    (e.currentTarget as HTMLElement).style.color = "var(--text)";
                    (e.currentTarget as HTMLElement).style.background = "var(--surface-hover)";
                  }}
                  onMouseLeave={e => {
                    (e.currentTarget as HTMLElement).style.color = "var(--text-muted)";
                    (e.currentTarget as HTMLElement).style.background = "transparent";
                  }}
                >
                  ✕
                </button>
              </div>
            </div>

            <div className="flex-1 overflow-hidden">
              {isFile && isEditing ? (
                <textarea
                  value={fileModal!.editContent}
                  onChange={(e) => setSandboxModal((prev) => prev?.kind === "file" ? { ...prev, editContent: e.target.value } : prev)}
                  className="w-full h-full text-sm px-6 py-5 resize-none outline-none leading-relaxed"
                  style={{
                    background: "var(--bg)",
                    color: "var(--text-secondary)",
                    fontFamily: "var(--font-mono)",
                    caretColor: "var(--accent)",
                  }}
                  spellCheck={false}
                />
              ) : isImage ? (
                <div
                  className="w-full h-full flex items-center justify-center p-8 overflow-auto"
                  style={{ background: "var(--bg)" }}
                >
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={fileUrl} alt={name} className="max-w-full max-h-full object-contain rounded-lg" />
                </div>
              ) : isPdf ? (
                <iframe src={fileUrl} className="w-full h-full border-0" title={name} />
              ) : isSvg ? (
                <div
                  className="w-full h-full flex items-center justify-center p-8 overflow-auto"
                  style={{ background: "var(--bg)" }}
                  dangerouslySetInnerHTML={{ __html: sandboxModal.content }}
                />
              ) : isHtml ? (
                <iframe
                  srcDoc={sandboxModal.content}
                  sandbox="allow-scripts allow-forms allow-pointer-lock"
                  className="w-full h-full border-0"
                  title={name}
                />
              ) : (
                <div className="w-full h-full overflow-auto" style={{ background: "#272822" }}>
                  <SyntaxHighlighter
                    language={EXT_TO_LANG[ext] ?? "text"}
                    style={okaidia}
                    customStyle={{
                      margin: 0,
                      borderRadius: 0,
                      border: "none",
                      minHeight: "100%",
                      fontSize: "0.8125rem",
                      lineHeight: "1.65",
                      padding: "1.25rem 1.5rem",
                    }}
                    codeTagProps={{ style: { fontFamily: "var(--font-mono)" } }}
                    wrapLongLines={false}
                  >
                    {displayContent}
                  </SyntaxHighlighter>
                </div>
              )}
            </div>
          </div>
        </div>
      );
    })()}
    </>
  );
}
