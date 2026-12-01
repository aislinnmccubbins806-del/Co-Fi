"""Opt-in bridge for the Rust Claude stream transport."""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from .claude_transport import ClaudeStreamProcess
from .rust_provider_transport import RustProviderTransport
from .transport import TransportError


class RustClaudeStreamProcess(RustProviderTransport):
    def __init__(self, service: Path, argv: list[str], cwd: Path, *, env_overrides: dict[str, str] | None = None) -> None:
        super().__init__(service, argv, cwd, jsonrpc=False, env_overrides=env_overrides, protocol="claude-stream")

    # Use the same UUID and user message validation as the existing adapter.
    send_user = ClaudeStreamProcess.send_user

    def _send(self, record: dict[str, Any]) -> None:
        self._call("stream_send", {"body": record})

    def control(self, request: dict[str, Any], timeout: float = 30.0) -> Any:
        return self.control_response(request, timeout=timeout).get("response")

    def control_response(self, request: dict[str, Any], timeout: float = 30.0) -> dict[str, Any]:
        if not isinstance(request, dict) or not isinstance(request.get("subtype"), str) or not request["subtype"]:
            raise ValueError("A control request subtype is required")
        if not 0 < timeout <= 3600:
            raise ValueError("Invalid provider timeout")
        deadline = time.monotonic() + timeout
        result = self._call("control", {"body": request, "timeout_ms": max(1, int(timeout * 1000))}, timeout + 2)
        message = self._ordered_response(result, deadline)
        envelope = message.get("response")
        if not isinstance(envelope, dict):
            raise TransportError("Provider returned an invalid control response")
        if envelope.get("subtype") != "success":
            raise TransportError(str(envelope.get("error", "Provider rejected the control request")))
        return envelope
