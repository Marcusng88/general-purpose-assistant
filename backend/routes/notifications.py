"""Server-sent events stream for server-initiated push notifications."""

import asyncio
import json
from typing import AsyncGenerator

from fastapi import APIRouter

from services.streaming import sse_response

router = APIRouter(prefix="/notifications")


@router.get("/stream")
async def notifications_stream() -> None:
    """Long-lived SSE stream for server-initiated push notifications.

    Heartbeat and cron jobs push messages here; the frontend listens via
    EventSource and displays them as dismissable banners.
    Keepalive comments are sent every 25 s to prevent proxy timeouts.
    """
    from services.notifications import subscribe, unsubscribe

    q = subscribe()

    async def _gen() -> AsyncGenerator[str, None]:
        try:
            while True:
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=25)
                    yield f"data: {json.dumps(msg)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        except asyncio.CancelledError:
            pass
        finally:
            unsubscribe(q)

    return sse_response(_gen())
