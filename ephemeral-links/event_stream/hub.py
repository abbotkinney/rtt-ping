import asyncio
from collections import defaultdict

class EventHub:
    def __init__(self):
        self._subscribers = defaultdict(set)

    async def publish(self, session_id, event):
        for queue in tuple(self._subscribers[session_id]):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                pass

    async def subscribe(self, session_id):
        queue = asyncio.Queue(maxsize=64)
        self._subscribers[session_id].add(queue)
        try:
            while True:
                try:
                    yield await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield None
        finally:
            self._subscribers[session_id].discard(queue)
            if not self._subscribers[session_id]:
                self._subscribers.pop(session_id, None)
