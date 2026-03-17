"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import MessageBubble, {
  type Artifact,
  type Message,
  type Step,
  type ToolCall,
} from "./MessageBubble";

/* ── Constants ──────────────────────────────────────────────── */

const BACKEND_URL = "/api";
const THREAD_KEY = "gpa_thread_id";
const SUBAGENT_NAMES = new Set(["research_agent", "code_agent", "writing_agent"]);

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

  /* ── refs ── */
  const bottomRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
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
                  prev.map((m) =>
                    m.id === assistantId
                      ? { ...m, artifacts: [...(m.artifacts ?? []), newArtifact] }
                      : m
                  )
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
                  prev.map((m) =>
                    m.id === assistantId
                      ? { ...m, artifacts: [...(m.artifacts ?? []), newArtifact] }
                      : m
                  )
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
     handleSend — called by textarea / send button
  ───────────────────────────────────────────────────────────── */
  const handleSend = () => {
    const text = input.trim();
    if (!text || hasInterrupt) return;
    setInput("");
    if (textareaRef.current) textareaRef.current.style.height = "auto";
    sendMessage(text);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSend();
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
    <><div className="flex flex-col h-screen bg-[#0f0f0f]">
      {/* ── Header ── */}
      <header className="flex items-center justify-between px-5 py-3 border-b border-zinc-800 shrink-0">
        <div className="flex items-center gap-2">
          <span className="text-indigo-400 text-lg">✦</span>
          <span className="font-semibold text-zinc-100 text-base">
            General Purpose Assistant
          </span>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={loadArtifacts}
            title="View workspace artifacts"
            className={`text-xs border px-3 py-1.5 rounded-lg transition-colors ${
              showArtifacts
                ? "text-indigo-400 border-indigo-600 hover:border-indigo-400"
                : "text-zinc-500 hover:text-zinc-300 border-zinc-700 hover:border-zinc-500"
            }`}
          >
            Artifacts
          </button>
          <button
            onClick={loadSandbox}
            title="Sandbox — workspace files and chat artifacts"
            className={`text-xs border px-3 py-1.5 rounded-lg transition-colors ${
              showSandbox
                ? "text-emerald-400 border-emerald-600 hover:border-emerald-400"
                : "text-zinc-500 hover:text-zinc-300 border-zinc-700 hover:border-zinc-500"
            }`}
          >
            Sandbox
          </button>
          {threadId && (
            <button
              onClick={loadHistory}
              title="Time travel — view checkpoint history"
              className="text-xs text-zinc-500 hover:text-zinc-300 border border-zinc-700 hover:border-zinc-500 px-3 py-1.5 rounded-lg transition-colors"
            >
              History
            </button>
          )}
          <button
            onClick={handleNewChat}
            className="text-xs text-zinc-500 hover:text-zinc-300 border border-zinc-700 hover:border-zinc-500 px-3 py-1.5 rounded-lg transition-colors"
          >
            New chat
          </button>
        </div>
      </header>

      {/* ── Body ── */}
      <div className="flex flex-1 overflow-hidden">
        {/* ── Artifacts panel ── */}
        {showArtifacts && (
          <aside className="w-64 shrink-0 border-r border-zinc-800 flex flex-col bg-[#0d0d0d]">
            <div className="flex items-center justify-between px-4 py-3 border-b border-zinc-800">
              <span className="text-xs font-medium text-zinc-400">Workspace Artifacts</span>
              <button
                onClick={() => setShowArtifacts(false)}
                className="text-zinc-600 hover:text-zinc-400 text-sm leading-none transition-colors"
              >
                ✕
              </button>
            </div>
            <div className="flex-1 overflow-y-auto py-1">
              {artifactFiles.length === 0 ? (
                <p className="text-xs text-zinc-600 px-4 py-3">No artifacts found.</p>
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
                      className="flex items-center px-4 py-2.5 hover:bg-zinc-800/60 transition-colors border-b border-zinc-800/50 last:border-0 group cursor-pointer"
                      onClick={() => openArtifactModal(file)}
                    >
                      <span className="text-sm shrink-0 mr-2">{icon}</span>
                      <div className="min-w-0 flex-1">
                        <div className="text-xs font-medium text-zinc-300 truncate group-hover:text-zinc-100 transition-colors">
                          {file.name}
                        </div>
                        <div className="text-[10px] text-zinc-600 mt-0.5 uppercase tracking-wide">{ext || "file"}</div>
                      </div>
                      <div className="flex items-center gap-1.5 ml-2 shrink-0">
                        <span className="text-zinc-700 group-hover:text-zinc-500 text-xs">↗</span>
                        <button
                          onClick={(e) => deleteArtifact(e, file)}
                          title="Delete artifact"
                          className="opacity-0 group-hover:opacity-100 text-zinc-600 hover:text-red-400 transition-all text-xs w-5 h-5 flex items-center justify-center rounded hover:bg-red-400/10"
                        >
                          🗑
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
          <aside className="w-72 shrink-0 border-r border-zinc-800 flex flex-col bg-[#0d0d0d]">
            <div className="flex items-center justify-between px-4 py-3 border-b border-zinc-800">
              <span className="text-xs font-medium text-zinc-400">Sandbox</span>
              <div className="flex items-center gap-2">
                <button
                  onClick={async () => {
                    try {
                      const res = await fetch(`${BACKEND_URL}/workspace`);
                      const data = await res.json();
                      setSandboxFiles(data.files ?? []);
                    } catch { /* ignore */ }
                  }}
                  title="Refresh workspace files"
                  className="text-zinc-600 hover:text-zinc-300 text-sm leading-none transition-colors"
                >
                  ↻
                </button>
                <button
                  onClick={() => setShowSandbox(false)}
                  className="text-zinc-600 hover:text-zinc-400 text-sm leading-none transition-colors"
                >
                  ✕
                </button>
              </div>
            </div>
            <div className="flex-1 overflow-y-auto">
              {/* Chat Artifacts section */}
              {chatArtifacts.length > 0 && (
                <>
                  <div className="px-4 py-2 text-[10px] uppercase tracking-widest text-zinc-600 border-b border-zinc-800/50 bg-zinc-900/30">
                    Chat Artifacts
                  </div>
                  {chatArtifacts.map((artifact) => (
                    <div
                      key={artifact.id}
                      className="flex items-center px-4 py-2.5 hover:bg-zinc-800/60 transition-colors border-b border-zinc-800/30 last:border-0 group cursor-pointer"
                      onClick={() => openSandboxArtifact(artifact)}
                    >
                      <span className="text-sm shrink-0 mr-2">
                        {artifact.artifact_type === "html" ? "🌐" : "🖼"}
                      </span>
                      <div className="min-w-0 flex-1">
                        <div className="text-xs font-medium text-zinc-300 truncate group-hover:text-zinc-100 transition-colors">
                          {artifact.title ?? `${artifact.artifact_type.toUpperCase()} Artifact`}
                        </div>
                        <div className="text-[10px] text-zinc-600 mt-0.5 uppercase tracking-wide">
                          {artifact.artifact_type}
                        </div>
                      </div>
                      <span className="text-zinc-700 group-hover:text-zinc-500 text-xs shrink-0 ml-2">↗</span>
                    </div>
                  ))}
                </>
              )}
              {/* Workspace Files section */}
              {sandboxFiles.length > 0 && (
                <>
                  <div className="px-4 py-2 text-[10px] uppercase tracking-widest text-zinc-600 border-b border-zinc-800/50 bg-zinc-900/30">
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
                        className="flex items-center px-4 py-2.5 hover:bg-zinc-800/60 transition-colors border-b border-zinc-800/30 last:border-0 group cursor-pointer"
                        onClick={() => openSandboxFile(file)}
                      >
                        <span className="text-sm shrink-0 mr-2">{icon}</span>
                        <div className="min-w-0 flex-1">
                          <div className="text-xs font-medium text-zinc-300 truncate group-hover:text-zinc-100 transition-colors">
                            {file.name}
                          </div>
                          <div className="text-[10px] text-zinc-600 mt-0.5 uppercase tracking-wide">{ext || "file"}</div>
                        </div>
                        <div className="flex items-center gap-1.5 ml-2 shrink-0">
                          <span className="text-zinc-700 group-hover:text-zinc-500 text-xs">↗</span>
                          <button
                            onClick={(e) => deleteSandboxFile(e, file)}
                            title="Delete file"
                            className="opacity-0 group-hover:opacity-100 text-zinc-600 hover:text-red-400 transition-all text-xs w-5 h-5 flex items-center justify-center rounded hover:bg-red-400/10"
                          >
                            🗑
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </>
              )}
              {chatArtifacts.length === 0 && sandboxFiles.length === 0 && (
                <p className="text-xs text-zinc-600 px-4 py-3">Sandbox is empty.</p>
              )}
            </div>
          </aside>
        )}

        {/* ── Time travel history sidebar ── */}
        {showHistory && (
          <aside className="w-60 shrink-0 border-r border-zinc-800 flex flex-col bg-[#0d0d0d]">
            <div className="flex items-center justify-between px-4 py-3 border-b border-zinc-800">
              <span className="text-xs font-medium text-zinc-400">
                Checkpoints
              </span>
              <button
                onClick={() => setShowHistory(false)}
                className="text-zinc-600 hover:text-zinc-400 text-sm leading-none transition-colors"
              >
                ✕
              </button>
            </div>
            <div className="flex-1 overflow-y-auto py-1">
              {threadHistory.length === 0 ? (
                <p className="text-xs text-zinc-600 px-4 py-3">
                  No checkpoints found.
                </p>
              ) : (
                threadHistory.map((entry, i) => (
                  <button
                    key={entry.checkpointId}
                    onClick={() => handleTimeTravel(entry.checkpointId)}
                    className="w-full text-left px-4 py-2.5 hover:bg-zinc-800/60 transition-colors border-b border-zinc-800/50 last:border-0"
                  >
                    <div className="text-xs text-zinc-300 font-medium">
                      Step {threadHistory.length - i}
                    </div>
                    <div className="text-[11px] text-zinc-600 mt-0.5">
                      {entry.messageCount} msg
                      {entry.messageCount !== 1 ? "s" : ""}
                    </div>
                    {entry.next.length > 0 && (
                      <div className="text-[10px] text-indigo-500 mt-0.5">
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
        <div className="flex flex-col flex-1 overflow-hidden">
          {/* Messages */}
          <div className="flex-1 overflow-y-auto py-4">
            {showOverview ? (
              /* ── Overview / empty state ── */
              <div className="flex flex-col items-center justify-center h-full gap-4 px-6">
                <div className="text-indigo-500/30 text-6xl select-none">
                  ✦
                </div>
                <h1 className="text-zinc-400 font-semibold text-lg">
                  General Purpose Assistant
                </h1>
                <p className="text-sm text-zinc-600 text-center max-w-sm">
                  Multi-agent AI with web search, code execution, research &
                  writing capabilities.
                </p>
                <div className="grid grid-cols-2 gap-2 w-full max-w-sm mt-2">
                  {[
                    {
                      label: "Web Search",
                      hint: "Search for current info",
                      prompt: "Search the web for the latest AI news",
                    },
                    {
                      label: "Run Code",
                      hint: "Write & execute Python",
                      prompt: "Write and run a Python script that prints a Fibonacci sequence",
                    },
                    {
                      label: "Research",
                      hint: "Deep research with citations",
                      prompt: "Research the history of large language models",
                    },
                    {
                      label: "Writing",
                      hint: "Drafts, emails, reports",
                      prompt: "Write a professional email introducing our product",
                    },
                  ].map((cap) => (
                    <button
                      key={cap.label}
                      onClick={() => {
                        setInput(cap.prompt);
                        textareaRef.current?.focus();
                      }}
                      className="text-left p-3 rounded-xl border border-zinc-800 hover:border-zinc-700 bg-zinc-900/40 hover:bg-zinc-800/40 transition-colors"
                    >
                      <div className="text-xs font-medium text-zinc-300">
                        {cap.label}
                      </div>
                      <div className="text-[11px] text-zinc-600 mt-0.5">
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
          <div className="border-t border-zinc-800 px-4 py-3 shrink-0">
            <div className="max-w-3xl mx-auto">
              {/* Queue indicator */}
              {queuedCount > 0 && (
                <div className="text-[11px] text-zinc-600 mb-1.5 ml-1">
                  {queuedCount} message{queuedCount > 1 ? "s" : ""} queued
                </div>
              )}

              <div
                className={`flex items-end gap-2 bg-zinc-900 border rounded-2xl px-4 py-2 transition-colors ${
                  hasInterrupt
                    ? "border-yellow-600/50 opacity-60"
                    : "border-zinc-700 focus-within:border-indigo-500"
                }`}
              >
                <textarea
                  ref={textareaRef}
                  value={input}
                  onChange={handleInputChange}
                  onKeyDown={handleKeyDown}
                  placeholder={
                    hasInterrupt
                      ? "Waiting for approval…"
                      : "Message the assistant… (Enter to send, Shift+Enter for newline)"
                  }
                  rows={1}
                  disabled={hasInterrupt}
                  className="flex-1 bg-transparent text-zinc-100 placeholder:text-zinc-600 text-sm resize-none outline-none py-1 min-h-[28px] max-h-[160px] disabled:cursor-not-allowed"
                />
                <button
                  onClick={handleSend}
                  disabled={!input.trim() || hasInterrupt}
                  className="flex-shrink-0 w-8 h-8 rounded-xl bg-indigo-600 hover:bg-indigo-500 disabled:bg-zinc-700 disabled:cursor-not-allowed flex items-center justify-center transition-colors mb-0.5"
                  aria-label="Send"
                >
                  {isStreaming && !hasInterrupt ? (
                    <span className="w-3 h-3 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                  ) : (
                    <svg
                      className="w-4 h-4 text-white"
                      fill="none"
                      viewBox="0 0 24 24"
                      stroke="currentColor"
                      strokeWidth={2}
                    >
                      <path
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        d="M5 12h14M12 5l7 7-7 7"
                      />
                    </svg>
                  )}
                </button>
              </div>

              {threadId && (
                <p className="text-[11px] text-zinc-700 mt-1.5 ml-1">
                  Thread: {threadId}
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
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 backdrop-blur-sm"
          onClick={(e) => { if (e.target === e.currentTarget) setArtifactModal(null); }}
        >
          <div className="relative flex flex-col bg-[#111] border border-zinc-700 rounded-2xl shadow-2xl w-[90vw] h-[88vh] max-w-6xl overflow-hidden">
            {/* Modal header */}
            <div className="flex items-center justify-between px-5 py-3 border-b border-zinc-800 shrink-0">
              <div className="flex items-center gap-3 min-w-0">
                <span className="text-zinc-100 text-sm font-medium truncate">{artifactModal.name}</span>
                <span className="text-[10px] uppercase tracking-widest text-zinc-600 border border-zinc-700 px-2 py-0.5 rounded-full shrink-0">
                  {ext || "file"}
                </span>
              </div>
              <div className="flex items-center gap-2 shrink-0 ml-4">
                <a
                  href={fileUrl}
                  download={artifactModal.name}
                  className="text-xs text-zinc-500 hover:text-zinc-300 border border-zinc-700 hover:border-zinc-500 px-3 py-1.5 rounded-lg transition-colors"
                >
                  Download
                </a>
                <button
                  onClick={(e) => {
                    deleteArtifact(e, { path: artifactModal.path, name: artifactModal.name });
                  }}
                  className="text-xs text-zinc-500 hover:text-red-400 border border-zinc-700 hover:border-red-500/50 px-3 py-1.5 rounded-lg transition-colors"
                >
                  Delete
                </button>
                <button
                  onClick={() => setArtifactModal(null)}
                  className="text-zinc-500 hover:text-zinc-200 text-lg leading-none transition-colors w-8 h-8 flex items-center justify-center rounded-lg hover:bg-zinc-800"
                >
                  ✕
                </button>
              </div>
            </div>

            {/* Modal body */}
            <div className="flex-1 overflow-hidden">
              {isImage ? (
                <div className="w-full h-full flex items-center justify-center p-8 bg-zinc-950/50">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src={fileUrl}
                    alt={artifactModal.name}
                    className="max-w-full max-h-full object-contain rounded-lg"
                  />
                </div>
              ) : isPdf ? (
                <iframe
                  src={fileUrl}
                  className="w-full h-full border-0"
                  title={artifactModal.name}
                />
              ) : isSvg ? (
                <div
                  className="w-full h-full flex items-center justify-center p-8 bg-zinc-950/50 overflow-auto"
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
                <pre className="w-full h-full overflow-auto text-sm text-zinc-300 px-6 py-5 leading-relaxed whitespace-pre-wrap break-words font-mono bg-transparent">
                  {formattedContent}
                </pre>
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
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 backdrop-blur-sm"
          onClick={(e) => { if (e.target === e.currentTarget) setSandboxModal(null); }}
        >
          <div className="relative flex flex-col bg-[#111] border border-zinc-700 rounded-2xl shadow-2xl w-[90vw] h-[88vh] max-w-6xl overflow-hidden">
            {/* Modal header */}
            <div className="flex items-center justify-between px-5 py-3 border-b border-zinc-800 shrink-0">
              <div className="flex items-center gap-3 min-w-0">
                <span className="text-zinc-100 text-sm font-medium truncate">{name}</span>
                <span className="text-[10px] uppercase tracking-widest text-zinc-600 border border-zinc-700 px-2 py-0.5 rounded-full shrink-0">
                  {isArtifact ? sandboxModal.artifact_type : (ext || "file")}
                </span>
                {isEditing && (
                  <span className="text-[10px] text-yellow-500 border border-yellow-600/40 px-2 py-0.5 rounded-full shrink-0">editing</span>
                )}
              </div>
              <div className="flex items-center gap-2 shrink-0 ml-4">
                {isFile && !isImage && !isPdf && (
                  <a
                    href={fileUrl}
                    download={fileModal!.name}
                    className="text-xs text-zinc-500 hover:text-zinc-300 border border-zinc-700 hover:border-zinc-500 px-3 py-1.5 rounded-lg transition-colors"
                  >
                    Download
                  </a>
                )}
                {canEdit && !isEditing && (
                  <button
                    onClick={() => setSandboxModal((prev) => prev?.kind === "file" ? { ...prev, isEditing: true, editContent: prev.content } : prev)}
                    className="text-xs text-zinc-500 hover:text-indigo-400 border border-zinc-700 hover:border-indigo-500/50 px-3 py-1.5 rounded-lg transition-colors"
                  >
                    Edit
                  </button>
                )}
                {canEdit && isEditing && (
                  <>
                    <button
                      onClick={saveEditedFile}
                      className="text-xs text-emerald-400 hover:text-emerald-300 border border-emerald-700/50 hover:border-emerald-500 px-3 py-1.5 rounded-lg transition-colors"
                    >
                      Save
                    </button>
                    <button
                      onClick={() => setSandboxModal((prev) => prev?.kind === "file" ? { ...prev, isEditing: false } : prev)}
                      className="text-xs text-zinc-500 hover:text-zinc-300 border border-zinc-700 hover:border-zinc-500 px-3 py-1.5 rounded-lg transition-colors"
                    >
                      Cancel
                    </button>
                  </>
                )}
                {isFile && (
                  <button
                    onClick={(e) => deleteSandboxFile(e, { path: fileModal!.path, name: fileModal!.name })}
                    className="text-xs text-zinc-500 hover:text-red-400 border border-zinc-700 hover:border-red-500/50 px-3 py-1.5 rounded-lg transition-colors"
                  >
                    Delete
                  </button>
                )}
                <button
                  onClick={() => setSandboxModal(null)}
                  className="text-zinc-500 hover:text-zinc-200 text-lg leading-none transition-colors w-8 h-8 flex items-center justify-center rounded-lg hover:bg-zinc-800"
                >
                  ✕
                </button>
              </div>
            </div>

            {/* Modal body */}
            <div className="flex-1 overflow-hidden">
              {isFile && isEditing ? (
                <textarea
                  value={fileModal!.editContent}
                  onChange={(e) => setSandboxModal((prev) => prev?.kind === "file" ? { ...prev, editContent: e.target.value } : prev)}
                  className="w-full h-full bg-transparent text-zinc-300 text-sm font-mono px-6 py-5 resize-none outline-none leading-relaxed"
                  spellCheck={false}
                />
              ) : isImage ? (
                <div className="w-full h-full flex items-center justify-center p-8 bg-zinc-950/50">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={fileUrl} alt={name} className="max-w-full max-h-full object-contain rounded-lg" />
                </div>
              ) : isPdf ? (
                <iframe src={fileUrl} className="w-full h-full border-0" title={name} />
              ) : isSvg ? (
                <div
                  className="w-full h-full flex items-center justify-center p-8 bg-zinc-950/50 overflow-auto"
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
                <pre className="w-full h-full overflow-auto text-sm text-zinc-300 px-6 py-5 leading-relaxed whitespace-pre-wrap break-words font-mono bg-transparent">
                  {displayContent}
                </pre>
              )}
            </div>
          </div>
        </div>
      );
    })()}
    </>
  );
}
