"""In-process SSE broadcast channel for server-initiated push notifications.

Heartbeat and cron jobs call broadcast() to push a message to all connected
frontend clients without polling.
"""

import asyncio

# Set of per-client queues; each connected /notifications/stream client has one
_subscribers: set[asyncio.Queue] = set()


def subscribe() -> asyncio.Queue:
    """Register a new SSE client and return its dedicated queue."""
    q: asyncio.Queue = asyncio.Queue()
    _subscribers.add(q)
    return q


def unsubscribe(q: asyncio.Queue) -> None:
    """Remove a client queue when the SSE connection closes."""
    _subscribers.discard(q)


async def broadcast(message: dict) -> None:
    """Push a message to every connected SSE client."""
    for q in list(_subscribers):
        await q.put(message)
