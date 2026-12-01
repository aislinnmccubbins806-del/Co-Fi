"""Bounded Claude stream-json control transport for the session adapter."""
from __future__ import annotations

import json
import os
import queue
import subprocess
import uuid
from pathlib import Path
from typing import Any

from .transport import JsonRpcProcess, MAX_LINE, TransportError, _ConnectionFailure


def claude_process(argv: list[str], cwd: Path, *, env_overrides: dict[str, str] | None = None,
                   transport: str = "environment", rust_service: Path | None = None) -> Any:
    """Use the native stream service only when explicitly configured."""
    if transport not in {"environment", "python", "rust"}:
        raise ValueError("Invalid provider transport selection")
    service = (os.environ.get("COFAI_EXPERIMENTAL_RUST_PROVIDER_SERVICE") if transport == "environment"
               else rust_service if transport == "rust" else None)
    if transport == "rust" and service is None:
        raise ValueError("Rust provider service is required")
    if service:
        from .rust_claude_transport import RustClaudeStreamProcess
        path = Path(service).resolve(strict=True)
        if not path.is_file():
            raise ValueError("Rust provider service must be a file")
        return RustClaudeStreamProcess(path, argv, cwd, env_overrides=env_overrides)
    return ClaudeStreamProcess(argv, cwd, env_overrides=env_overrides)


class ClaudeStreamProcess(JsonRpcProcess):
    """Route control responses separately from provider-initiated events.

    This class does not start a provider until ``start`` is called and does
    not answer permission or other provider-initiated requests automatically.
    """

    def __init__(self, argv: list[str], cwd: Path, *, env_overrides: dict[str, str] | None = None) -> None:
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        super().__init__(argv, cwd, jsonrpc=False, creationflags=flags, env_overrides=env_overrides)

    def control(self, request: dict[str, Any], timeout: float = 30.0) -> Any:
        return self.control_response(request, timeout=timeout).get("response")

    def control_response(self, request: dict[str, Any], timeout: float = 30.0) -> dict[str, Any]:
        """Return the full success envelope, including pending request fields."""
        if not isinstance(request, dict) or not isinstance(request.get("subtype"), str) or not request["subtype"]:
            raise ValueError("A control request subtype is required")
        response: queue.Queue[dict[str, Any] | _ConnectionFailure] = queue.Queue(maxsize=1)
        with self._lock:
            if self._closed:
                raise TransportError("Provider connection closed")
            self._next_id += 1
            request_id = f"cofai-{self._next_id}"
            self._pending[request_id] = response
        try:
            self._send({"type": "control_request", "request_id": request_id, "request": request})
            try:
                message = response.get(timeout=timeout)
            except queue.Empty as error:
                raise TransportError("Provider did not respond to control request; outcome may be unknown") from error
            if isinstance(message, _ConnectionFailure):
                raise TransportError(message.reason)
            if "error" in message:
                raise TransportError(str(message["error"]))
            result = message.get("response")
            if not isinstance(result, dict):
                raise TransportError("Provider returned an invalid control response")
            if result.get("subtype") != "success":
                raise TransportError(str(result.get("error", "Provider rejected the control request")))
            return result
        finally:
            with self._lock:
                self._pending.pop(request_id, None)

    def send_user(self, text: str, session_id: str, *, message_id: str | None = None) -> None:
        """Send one text record; the caller must control turn concurrency."""
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Message cannot be empty")
        try:
            if not isinstance(session_id, str) or str(uuid.UUID(session_id)) != session_id:
                raise ValueError
        except (ValueError, AttributeError) as error:
            raise ValueError("Claude session ID must be a canonical UUID") from error
        record = {"type": "user", "message": {"role": "user", "content": text},
                  "parent_tool_use_id": None, "session_id": session_id}
        if message_id is not None:
            try:
                if not isinstance(message_id, str) or str(uuid.UUID(message_id)) != message_id:
                    raise ValueError
            except (ValueError, AttributeError) as error:
                raise ValueError("Claude message ID must be a canonical UUID") from error
            record["uuid"] = message_id
        self._send(record)

    def _read(self) -> None:
        assert self.process is not None and self.process.stdout is not None
        try:
            while True:
                line = self.process.stdout.readline(MAX_LINE + 1)
                if not line:
                    break
                if len(line) > MAX_LINE or not line.endswith(b"\n"):
                    raise TransportError("Provider sent an oversized or incomplete message")
                message = json.loads(line.decode("utf-8"))
                if not isinstance(message, dict) or not isinstance(message.get("type"), str):
                    raise TransportError("Provider sent an invalid stream message")
                if message["type"] == "control_response":
                    result = message.get("response")
                    request_id = result.get("request_id") if isinstance(result, dict) else None
                    if not isinstance(request_id, str) or not request_id:
                        raise TransportError("Provider sent an invalid control response ID")
                    with self._lock:
                        pending = self._pending.get(request_id)
                    if pending is not None:
                        pending.put_nowait(message)
                else:
                    self.events.put_nowait(message)
        except (OSError, UnicodeError, ValueError, queue.Full, TransportError) as error:
            self._fail("Provider event buffer overflow" if isinstance(error, queue.Full) else str(error))
            if self.process.poll() is None:
                self.process.terminate()
        finally:
            if self._stderr_thread is not None:
                self._stderr_thread.join(timeout=0.2)
            self._fail("Provider connection closed")
