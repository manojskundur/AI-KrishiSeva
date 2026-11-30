"""
Thread-safe in-memory real-time event broadcaster for live bidding and payment updates.
Streams events over Server-Sent Events (SSE) with zero external broker dependencies.
"""

import json
import queue
import threading
from typing import Any, Dict, Iterator, List


class BiddingEventBus:
    """Pub/sub hub distributing live bid, acceptance, and payment events to subscribers."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: List[queue.Queue] = []

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=100)
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def publish(self, event_type: str, payload: Dict[str, Any]) -> None:
        message = {"type": event_type, "data": payload}
        with self._lock:
            subscribers = list(self._subscribers)
        for q in subscribers:
            try:
                q.put_nowait(message)
            except queue.Full:
                try:
                    q.get_nowait()
                    q.put_nowait(message)
                except queue.Empty:
                    pass

    def stream_events(self, q: queue.Queue, heartbeat_seconds: int = 15) -> Iterator[str]:
        """Yields SSE-formatted strings until client disconnects."""
        yield f"event: connected\ndata: {json.dumps({'status': 'live'})}\n\n"
        while True:
            try:
                event = q.get(timeout=heartbeat_seconds)
                yield f"event: {event['type']}\ndata: {json.dumps(event['data'])}\n\n"
            except queue.Empty:
                yield ": keepalive\n\n"


event_bus = BiddingEventBus()
