"""Bound retained provider event payloads by count and serialized size."""
from __future__ import annotations

import json
import queue
import threading
from collections import deque
from typing import Any

MAX_QUEUED_EVENT_BYTES = 4 * 1024 * 1024


def publish_disconnect(events: queue.Queue, event: dict[str, Any]) -> None:
    """Make room for a small final event even if a consumer drains concurrently."""
    while True:
        try:
            events.put_nowait(event)
            return
        except queue.Full:
            try:
                events.get_nowait()
            except queue.Empty:
                # Another consumer made room after put failed. Retry the put.
                continue


class BoundedEventQueue(queue.Queue):
    """Byte accounting runs under Queue's mutex alongside normal count limits.

    This estimates serialized payload size, not all Python object overhead.
    Internal manager barriers carry a threading.Event rather than provider data.
    """
    def _init(self, maxsize: int) -> None:
        super()._init(maxsize)
        self._sizes = deque()
        self._bytes = 0

    def _put(self, item: dict[str, Any]) -> None:
        size = self._measure(item)
        if self._bytes + size > MAX_QUEUED_EVENT_BYTES:
            raise queue.Full
        super()._put(item)
        self._sizes.append(size)
        self._bytes += size

    def _measure(self, item: dict[str, Any]) -> int:
        if item.get("method") == "cofai/internal_barrier" and isinstance(item.get("_barrier"), threading.Event):
            return 128
        return len(json.dumps(item, ensure_ascii=False).encode("utf-8")) + 128

    def _get(self) -> dict[str, Any]:
        item = super()._get()
        self._bytes -= self._sizes.popleft()
        return item


class HubEventQueue(BoundedEventQueue):
    """Estimate hub-event payloads, including non-JSON local identity objects.

    Unknown local objects are charged as references; their ownership and
    memory limits are handled elsewhere. Container cycles are counted once.
    """
    def _measure(self, item: dict[str, Any]) -> int:
        pending: list[Any] = [item]
        seen: set[int] = set()
        size = 0
        visited = 0
        while pending:
            value = pending.pop()
            visited += 1
            if visited > 100_000:
                raise queue.Full
            size += 64
            if isinstance(value, str):
                size += len(value.encode("utf-8", errors="surrogatepass"))
            elif isinstance(value, (bytes, bytearray)):
                size += len(value)
            elif isinstance(value, dict):
                if id(value) in seen:
                    continue
                seen.add(id(value))
                if visited + len(pending) + 2 * len(value) > 100_000:
                    raise queue.Full
                for key, nested in list(value.items()):
                    pending.append(key)
                    pending.append(nested)
            elif isinstance(value, (list, tuple, set, frozenset)):
                if id(value) in seen:
                    continue
                seen.add(id(value))
                if visited + len(pending) + len(value) > 100_000:
                    raise queue.Full
                pending.extend(value)
            if size > MAX_QUEUED_EVENT_BYTES:
                raise queue.Full
        return size
