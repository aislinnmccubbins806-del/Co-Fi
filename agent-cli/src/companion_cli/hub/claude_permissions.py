"""Explicit Claude tool-permission decisions for future hub integration."""
from __future__ import annotations

import copy
import hashlib
import threading
from typing import Any

from .claude_transport import ClaudeStreamProcess
from .transport import TransportError


class ClaudePermissionGate:
    """Track observed tool requests without automatically answering them."""

    def __init__(self, transport: ClaudeStreamProcess) -> None:
        self.transport = transport
        self._lock = threading.Lock()
        self._pending: dict[str, dict[str, Any]] = {}
        self._retired: dict[bytes, int] = {}
        self._retired_overflow = False

    @staticmethod
    def _key(request_id: str) -> bytes:
        return hashlib.sha256(request_id.encode('utf-8', errors='surrogatepass')).digest()

    def _retire(self, request_id: str) -> None:
        """Track a request that may still receive a cancellation; lock held."""
        if self._retired_overflow:
            return
        key = self._key(request_id)
        if ((key not in self._retired and len(self._retired) >= 16_384)
                or self._retired.get(key, 0) >= 0xffffffff):
            self._retired.clear()
            self._retired_overflow = True
            return
        self._retired[key] = self._retired.get(key, 0) + 1

    def observe(self, event: dict[str, Any]) -> None:
        if not isinstance(event, dict) or event.get("type") != "control_request":
            raise ValueError("Expected a Claude control request")
        request_id, request = event.get("request_id"), event.get("request")
        if (not isinstance(request_id, str) or not 0 < len(request_id) <= 256
                or not isinstance(request, dict) or request.get("subtype") != "can_use_tool"
                or not isinstance(request.get("tool_name"), str) or not request["tool_name"]
                or not isinstance(request.get("tool_use_id"), str) or not request["tool_use_id"]
                or not isinstance(request.get("input"), dict)):
            raise ValueError("Unsupported or malformed Claude permission request")
        interaction = request.get("requires_user_interaction", False)
        if type(interaction) is not bool or interaction:
            raise ValueError("Claude permission request requires an unsupported interactive control")
        with self._lock:
            if request_id in self._pending:
                raise TransportError("Claude reused an outstanding permission request ID")
            self._pending[request_id] = copy.deepcopy(request)

    def cancel(self, request_id: str) -> bool:
        """Forget a provider-withdrawn request without sending a decision."""
        with self._lock:
            key = self._key(request_id)
            retired = self._retired.get(key, 0)
            active = request_id in self._pending
            if self._retired_overflow:
                if active:
                    raise TransportError("Claude permission cancellation is ambiguous after tracking capacity was reached")
                return False
            if retired and active:
                raise TransportError("Claude sent an ambiguous cancellation for a reused permission ID")
            if retired:
                if retired == 1:
                    del self._retired[key]
                else:
                    self._retired[key] = retired - 1
                return False
            return self._pending.pop(request_id, None) is not None

    def clear(self) -> None:
        with self._lock:
            for request_id in self._pending:
                self._retire(request_id)
            self._pending.clear()

    def respond(self, request_id: str, choice: str) -> None:
        if choice not in {"allow", "deny"}:
            raise ValueError("Choose allow or deny")
        with self._lock:
            request = self._pending.get(request_id)
            if request is None:
                raise ValueError("Unknown or already resolved permission request")
            decision: dict[str, Any] = ({"behavior": "allow", "updatedInput": request["input"]} if choice == "allow"
                                        else {"behavior": "deny", "message": "Denied by user in Cof-Ai"})
            try:
                self.transport._send({"type": "control_response", "response": {
                    "subtype": "success", "request_id": request_id, "response": decision,
                }})
            finally:
                # A failed write can still have reached the provider. Never
                # send a second decision for an ambiguous outcome.
                self._retire(request_id)
                del self._pending[request_id]
