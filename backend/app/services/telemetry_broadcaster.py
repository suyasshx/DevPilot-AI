"""
DevPilot AI - Live run events over Server-Sent Events (SSE).

Events are kept in this process's memory. A viewer that connects late gets everything so far and
then follows along. Finished runs are replayed from the database, so the history is dropped
shortly after a run ends.
"""

import asyncio
import json
import logging
from typing import Any, AsyncGenerator, Dict, List, Optional, Set

logger = logging.getLogger(__name__)

TERMINAL_EVENTS = ("completed", "failed", "cancelled", "done")
# Long enough for a viewer that saw "running" in the database just before the run ended.
KEEP_FINISHED_SECONDS = 60


class TelemetryBroadcaster:
    """In-memory pub/sub hub, one channel per run. Everything runs on one event loop."""

    def __init__(self, max_history: int = 2000):
        self._subscribers: Dict[str, Set[asyncio.Queue]] = {}
        self._history: Dict[str, List[Dict[str, Any]]] = {}
        self._max_history = max_history

    @staticmethod
    def _format_sse(event_type: str, data: Any) -> str:
        """Formats data into standard Server-Sent Events wire format."""
        payload = json.dumps(data if isinstance(data, (dict, list)) else {"message": str(data)})
        return f"event: {event_type}\ndata: {payload}\n\n"

    def emit(self, run_id: str, event_type: str, data: Any) -> None:
        """Send an event to everyone watching the run and remember it for late viewers."""
        event = {"event_type": event_type, "data": data}
        history = self._history.setdefault(run_id, [])
        history.append(event)
        if len(history) > self._max_history:
            history.pop(0)
        for queue in self._subscribers.get(run_id, ()):
            if queue.full():
                queue.get_nowait()  # a stalled viewer loses old lines, never the final event
            queue.put_nowait(event)
        if event_type in TERMINAL_EVENTS:
            asyncio.get_running_loop().call_later(KEEP_FINISHED_SECONDS, self.clear_run, run_id)

    async def publish(self, run_id: str, event_type: str, data: Any) -> None:
        self.emit(run_id, event_type, data)

    async def subscribe(
        self,
        run_id: str,
        initial_history: bool = True,
        heartbeat_interval: float = 15.0,
        max_duration_seconds: Optional[float] = None,
    ) -> AsyncGenerator[str, None]:
        """Yield the run's events so far, then live ones until it ends."""
        queue: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self._subscribers.setdefault(run_id, set()).add(queue)
        past = list(self._history.get(run_id, [])) if initial_history else []
        try:
            for event in past:
                yield self._format_sse(event["event_type"], event["data"])
                if event["event_type"] in TERMINAL_EVENTS:
                    return

            # Bounded, so idle connections can't pile up forever.
            loop = asyncio.get_running_loop()
            deadline = loop.time() + max_duration_seconds if max_duration_seconds else None
            while True:
                if deadline is not None and loop.time() >= deadline:
                    yield self._format_sse("timeout", {"message": "Stream time limit reached; reconnect to continue."})
                    return
                wait_for = heartbeat_interval
                if deadline is not None:
                    wait_for = max(0.01, min(heartbeat_interval, deadline - loop.time()))
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=wait_for)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                    continue
                yield self._format_sse(event["event_type"], event["data"])
                if event["event_type"] in TERMINAL_EVENTS:
                    return
        finally:
            watching = self._subscribers.get(run_id)
            if watching is not None:
                watching.discard(queue)
                if not watching:
                    del self._subscribers[run_id]

    def clear_run(self, run_id: str) -> None:
        """Forget a finished run's events."""
        self._history.pop(run_id, None)


# Global singleton broadcaster instance
telemetry_broadcaster = TelemetryBroadcaster()
