"""SSE streaming helpers: event translation and response factory."""

import json
import re
from typing import AsyncGenerator

from fastapi.responses import StreamingResponse

from subagents import SUBAGENT_NAMES


# ── Artifact stream parser ─────────────────────────────────────────────────────

class ArtifactStreamParser:
    """
    Streaming artifact parser that detects <artifact> tags (and bare <svg>
    blocks) in a token stream and emits three events per artifact so the
    frontend can render in real-time:

        artifact_start  — opening tag fully parsed  (artifact_id, artifact_type, title)
        artifact_chunk  — body content as it arrives (artifact_id, content)
        artifact_end    — closing tag found          (artifact_id)

    Regular text outside artifacts is emitted as `token` events.

    Usage:
        parser = ArtifactStreamParser()
        for chunk in token_stream:
            for event in parser.feed(chunk):
                yield event
        for event in parser.flush():
            yield event
    """

    _ART_OPEN = "<artifact"
    _ART_CLOSE = "</artifact>"
    _SVG_OPEN = "<svg"
    _SVG_CLOSE = "</svg>"

    def __init__(self) -> None:
        self._buf = ""
        self._state = "normal"      # normal | buf_open | in_body
        self._counter = 0
        self._current_id: str | None = None
        self._current_kind: str | None = None   # "artifact" | "svg"
        self._svg_depth = 0

    # ── Public API ─────────────────────────────────────────────────────────────

    def feed(self, text: str) -> list[dict]:
        """Feed a text chunk; returns a list of events to emit."""
        self._buf += text
        events: list[dict] = []
        while True:
            prev = len(self._buf)
            if self._state == "normal":
                self._step_normal(events)
            elif self._state == "buf_open":
                self._step_buf_open(events)
            elif self._state == "in_body":
                self._step_in_body(events)
            else:
                break
            if len(self._buf) == prev:
                break   # no progress — need more input
        return events

    def flush(self) -> list[dict]:
        """Flush any remaining buffered content."""
        if not self._buf:
            return []
        events: list[dict] = []
        if self._state == "in_body" and self._current_id:
            events.append({"type": "artifact_chunk", "artifact_id": self._current_id, "content": self._buf})
            events.append({"type": "artifact_end", "artifact_id": self._current_id})
        else:
            events.append({"type": "token", "content": self._buf})
        self._buf = ""
        return events

    # ── State handlers ─────────────────────────────────────────────────────────

    def _step_normal(self, events: list[dict]) -> None:
        """Scan for artifact/svg openers; emit safe text as tokens."""
        art = self._buf.find(self._ART_OPEN)
        svg = self._buf.find(self._SVG_OPEN)
        candidates = [(p, k) for p, k in [(art, "artifact"), (svg, "svg")] if p >= 0]

        if not candidates:
            safe = self._safe_normal_len()
            if safe > 0:
                events.append({"type": "token", "content": self._buf[:safe]})
                self._buf = self._buf[safe:]
            return

        start, kind = min(candidates, key=lambda x: x[0])
        if start > 0:
            events.append({"type": "token", "content": self._buf[:start]})
            self._buf = self._buf[start:]
        self._state = "buf_open"
        self._current_kind = kind

    def _step_buf_open(self, events: list[dict]) -> None:
        """Buffer until the opening tag's '>' is found, then emit artifact_start."""
        gt = self._buf.find(">")
        if gt == -1:
            return  # need more data

        open_tag = self._buf[: gt + 1]
        self._buf = self._buf[gt + 1 :]
        self._counter += 1
        self._current_id = f"artifact_{self._counter}"

        if self._current_kind == "artifact":
            m = re.match(r"<artifact([^>]*)>", open_tag, re.DOTALL)
            if not m:
                # Malformed — treat as plain text
                events.append({"type": "token", "content": open_tag})
                self._reset()
                return
            attrs = m.group(1)
            type_m = re.search(r'type=["\']([^"\']+)["\']', attrs)
            title_m = re.search(r'title=["\']([^"\']+)["\']', attrs)
            artifact_type = type_m.group(1) if type_m else "html"
            title = title_m.group(1) if title_m else None
            events.append({
                "type": "artifact_start",
                "artifact_id": self._current_id,
                "artifact_type": artifact_type,
                "title": title,
            })
        else:
            # Bare <svg> — opening tag is first chunk of content
            events.append({
                "type": "artifact_start",
                "artifact_id": self._current_id,
                "artifact_type": "svg",
                "title": "Diagram",
            })
            events.append({"type": "artifact_chunk", "artifact_id": self._current_id, "content": open_tag})
            self._svg_depth = 1

        self._state = "in_body"

    def _step_in_body(self, events: list[dict]) -> None:
        """Stream body chunks until the matching close tag."""
        if self._current_kind == "svg":
            self._step_svg_body(events)
        else:
            self._step_artifact_body(events)

    def _step_artifact_body(self, events: list[dict]) -> None:
        close = self._buf.find(self._ART_CLOSE)
        if close == -1:
            safe = self._safe_body_len(self._ART_CLOSE)
            if safe > 0:
                events.append({"type": "artifact_chunk", "artifact_id": self._current_id, "content": self._buf[:safe]})
                self._buf = self._buf[safe:]
            return
        body = self._buf[:close]
        self._buf = self._buf[close + len(self._ART_CLOSE):]
        if body:
            events.append({"type": "artifact_chunk", "artifact_id": self._current_id, "content": body})
        events.append({"type": "artifact_end", "artifact_id": self._current_id})
        self._reset()

    def _step_svg_body(self, events: list[dict]) -> None:
        """Handle bare SVG body with depth tracking for nested <svg> elements."""
        while True:
            open_pos = self._buf.find(self._SVG_OPEN)
            close_pos = self._buf.find(self._SVG_CLOSE)

            if close_pos == -1:
                safe = self._safe_body_len(self._SVG_CLOSE)
                if safe > 0:
                    events.append({"type": "artifact_chunk", "artifact_id": self._current_id, "content": self._buf[:safe]})
                    self._buf = self._buf[safe:]
                return

            # Nested <svg opener before close
            if open_pos != -1 and open_pos < close_pos:
                gt = self._buf.find(">", open_pos)
                if gt == -1:
                    if open_pos > 0:
                        events.append({"type": "artifact_chunk", "artifact_id": self._current_id, "content": self._buf[:open_pos]})
                        self._buf = self._buf[open_pos:]
                    return
                self._svg_depth += 1
                chunk = self._buf[: gt + 1]
                self._buf = self._buf[gt + 1 :]
                events.append({"type": "artifact_chunk", "artifact_id": self._current_id, "content": chunk})
                continue

            # Found </svg>
            self._svg_depth -= 1
            end_pos = close_pos + len(self._SVG_CLOSE)
            if self._svg_depth > 0:
                # Still inside a nested svg
                chunk = self._buf[:end_pos]
                self._buf = self._buf[end_pos:]
                events.append({"type": "artifact_chunk", "artifact_id": self._current_id, "content": chunk})
                continue

            # Root SVG closed
            body = self._buf[:close_pos]
            self._buf = self._buf[end_pos:]
            if body:
                events.append({"type": "artifact_chunk", "artifact_id": self._current_id, "content": body})
            events.append({"type": "artifact_end", "artifact_id": self._current_id})
            self._reset()
            return

    # ── Helpers ────────────────────────────────────────────────────────────────

    def _reset(self) -> None:
        self._state = "normal"
        self._current_id = None
        self._current_kind = None
        self._svg_depth = 0

    def _safe_normal_len(self) -> int:
        """Bytes safe to emit without risking splitting a partial opener."""
        buf = self._buf
        min_safe = len(buf)
        for prefix in (self._ART_OPEN, self._SVG_OPEN):
            for i in range(1, len(prefix) + 1):
                if buf.endswith(prefix[:i]):
                    min_safe = min(min_safe, len(buf) - i)
                    break
        return min_safe

    def _safe_body_len(self, close_tag: str) -> int:
        """Bytes safe to emit in body state without risking splitting close tag."""
        buf = self._buf
        for i in range(len(close_tag), 0, -1):
            if buf.endswith(close_tag[:i]):
                return len(buf) - i
        return len(buf)


# ── Content helpers ────────────────────────────────────────────────────────────

def _extract_text(content) -> str | None:
    """Extract plain text from a LangChain message content value."""
    if isinstance(content, str):
        return content or None
    if isinstance(content, list):
        parts = [
            item["text"]
            for item in content
            if isinstance(item, dict) and item.get("type") == "text"
        ]
        return "".join(parts) or None
    return None


def _extract_reasoning(content) -> str | None:
    """
    Extract reasoning / thinking tokens from content blocks.
    Handles both Anthropic thinking blocks and Google/Gemini thought blocks.
    """
    if not isinstance(content, list):
        return None
    parts = []
    for item in content:
        if not isinstance(item, dict):
            continue
        t = item.get("type", "")
        if t == "thinking":
            parts.append(item.get("thinking", ""))
        elif t == "reasoning":
            parts.append(item.get("reasoning", ""))
    return "".join(parts) or None


def _safe_json(obj) -> str:
    """JSON-encode a value, falling back to str() if not serialisable."""
    try:
        return json.dumps(obj)
    except Exception:
        return json.dumps(str(obj))


# ── Core SSE streaming logic ───────────────────────────────────────────────────

async def stream_agent_events(
    agent,
    input_data,
    config: dict,
    active_subagent_runs: dict[str, str] | None = None,
) -> AsyncGenerator[str, None]:
    """
    Iterate agent.astream_events and translate each LangGraph event into a
    typed SSE packet understood by the frontend.

    Outbound event types
    ────────────────────
    thread_id        — resolved thread id
    token            — main-agent text chunk (artifact tags stripped)
    reasoning        — thinking / reasoning token (extended-thinking models)
    subagent_token   — token from a named subagent
    tool_start       — a tool invocation began  (includes args)
    tool_end         — a tool invocation ended  (includes result)
    interrupt        — HITL pause waiting for human decision
    artifact         — inline rendered content (html/svg) extracted from token stream
    structured_output — agent's structuredResponse value (if any)
    checkpoint       — latest checkpoint_id after the run
    error            — unrecoverable error
    done             — stream complete
    """
    if active_subagent_runs is None:
        active_subagent_runs = {}

    parser = ArtifactStreamParser()

    try:
        async for event in agent.astream_events(input_data, config=config, version="v2"):
            event_name = event.get("event", "")

            # ── LLM token stream ──────────────────────────────────────────────
            if event_name == "on_chat_model_stream":
                chunk = event["data"].get("chunk")
                if not (chunk and hasattr(chunk, "content")):
                    continue

                parent_ids: list[str] = event.get("parent_ids", [])
                active_subagent = next(
                    (active_subagent_runs[pid] for pid in parent_ids if pid in active_subagent_runs),
                    None,
                )

                # Reasoning / thinking tokens (skip for subagent streams)
                if not active_subagent:
                    reasoning = _extract_reasoning(chunk.content)
                    if reasoning:
                        yield f"data: {json.dumps({'type': 'reasoning', 'content': reasoning})}\n\n"

                text = _extract_text(chunk.content)
                if text:
                    if active_subagent:
                        yield f"data: {json.dumps({'type': 'subagent_token', 'content': text, 'agent': active_subagent})}\n\n"
                    else:
                        for evt in parser.feed(text):
                            yield f"data: {json.dumps(evt)}\n\n"

            # ── Tool start ────────────────────────────────────────────────────
            elif event_name == "on_tool_start":
                tool_name = event.get("name", "tool")
                run_id = event.get("run_id", "")
                args = event["data"].get("input", {})
                args_dict = args if isinstance(args, dict) else {}

                if tool_name in SUBAGENT_NAMES:
                    active_subagent_runs[run_id] = tool_name

                yield f"data: {json.dumps({'type': 'tool_start', 'tool': tool_name, 'tool_call_id': run_id, 'args': args_dict})}\n\n"

            # ── Tool end ──────────────────────────────────────────────────────
            elif event_name == "on_tool_end":
                tool_name = event.get("name", "tool")
                run_id = event.get("run_id", "")
                active_subagent_runs.pop(run_id, None)

                output = event["data"].get("output")
                if output is None:
                    result_text = ""
                elif isinstance(output, str):
                    result_text = output[:2000]
                else:
                    result_text = _safe_json(output)[:2000]

                yield f"data: {json.dumps({'type': 'tool_end', 'tool': tool_name, 'tool_call_id': run_id, 'result': result_text})}\n\n"

    except Exception as exc:
        # Human-in-the-loop interrupt surfaces as GraphInterrupt
        exc_type = type(exc).__name__
        if "Interrupt" in exc_type or "interrupt" in exc_type.lower():
            interrupts = getattr(exc, "interrupts", [])
            if interrupts:
                iv = interrupts[0]
                value = getattr(iv, "value", str(iv))
                if not isinstance(value, dict):
                    value = {"description": str(value)}
                yield f"data: {json.dumps({'type': 'interrupt', 'value': value})}\n\n"
            return  # don't emit done after interrupt

        yield f"data: {json.dumps({'type': 'error', 'message': str(exc)})}\n\n"

    # ── Flush artifact parser (emit any buffered text/artifacts) ───────────────
    for evt in parser.flush():
        yield f"data: {json.dumps(evt)}\n\n"

    # ── Post-stream: checkpoint + structured output ────────────────────────────
    try:
        state = await agent.aget_state(config)
        cp_id = state.config.get("configurable", {}).get("checkpoint_id")
        if cp_id:
            yield f"data: {json.dumps({'type': 'checkpoint', 'checkpoint_id': cp_id})}\n\n"

        structured = state.values.get("structuredResponse")
        if structured is not None:
            yield f"data: {json.dumps({'type': 'structured_output', 'data': structured})}\n\n"
    except Exception:
        pass

    yield f"data: {json.dumps({'type': 'done'})}\n\n"


def sse_response(generator: AsyncGenerator[str, None]) -> StreamingResponse:
    """Wrap an async generator as a proper SSE StreamingResponse."""
    return StreamingResponse(
        generator,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
