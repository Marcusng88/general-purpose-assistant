"""SSE streaming helpers: event translation and response factory."""

import json
from typing import AsyncGenerator

from fastapi.responses import StreamingResponse

from subagents import SUBAGENT_NAMES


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
    token            — main-agent text chunk
    reasoning        — thinking / reasoning token (extended-thinking models)
    subagent_token   — token from a named subagent
    tool_start       — a tool invocation began  (includes args)
    tool_end         — a tool invocation ended  (includes result)
    interrupt        — HITL pause waiting for human decision
    structured_output — agent's structuredResponse value (if any)
    checkpoint       — latest checkpoint_id after the run
    error            — unrecoverable error
    done             — stream complete
    """
    if active_subagent_runs is None:
        active_subagent_runs = {}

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
                        yield f"data: {json.dumps({'type': 'token', 'content': text})}\n\n"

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
