"""Bounded newline-delimited JSON-RPC over a local child process.

Provider-specific adapters own the protocol semantics. This transport never
starts a process until explicitly requested, and never approves server requests.
"""
from __future__ import annotations

import io
import json
import os
import queue
import re
import subprocess
import threading
from pathlib import Path
from typing import Any

from companion_cli.runtime_paths import native_binary
from .event_queue import BoundedEventQueue, publish_disconnect

MAX_LINE = 1_048_576


def initial_provider_transport() -> tuple[str, Path | None]:
    """Prefer the built native service; preserve explicit environment selection."""
    if os.environ.get('COFAI_EXPERIMENTAL_RUST_PROVIDER_SERVICE'):
        return 'environment', None
    service = native_binary('cofai-provider-service')
    if service.is_file():
        return 'rust', service
    # Source-only installs can still start; runtime failure never triggers fallback.
    return 'python', None


def provider_process(argv: list[str], cwd: Path, *, jsonrpc: bool = True,
                     env_overrides: dict[str, str] | None = None, transport: str = "environment",
                     rust_service: Path | None = None) -> Any:
    """Select the experimental native provider service only when explicitly configured."""
    if transport not in {"environment", "python", "rust"}:
        raise ValueError("Invalid provider transport selection")
    service = (os.environ.get("COFAI_EXPERIMENTAL_RUST_PROVIDER_SERVICE") if transport == "environment"
               else rust_service if transport == "rust" else None)
    if transport == "rust" and service is None:
        raise ValueError("Rust provider service is required")
    if service:
        from .rust_provider_transport import RustProviderTransport
        path = Path(service).resolve(strict=True)
        if not path.is_file():
            raise ValueError("Rust provider service must be a file")
        return RustProviderTransport(path, argv, cwd, jsonrpc=jsonrpc, env_overrides=env_overrides)
    return JsonRpcProcess(argv, cwd, jsonrpc=jsonrpc, env_overrides=env_overrides)


class TransportError(RuntimeError):
    pass


class RemoteRpcError(TransportError):
    """An explicit error response, distinct from a broken connection."""

    def __init__(self, payload: Any) -> None:
        self.message = payload.get("message") if isinstance(payload, dict) and isinstance(payload.get("message"), str) else "Remote request rejected"
        super().__init__(str(payload))


class _ConnectionFailure:
    def __init__(self, reason: str) -> None:
        self.reason = reason


class JsonRpcProcess:
    def __init__(self, argv: list[str], cwd: Path, *, jsonrpc: bool = True, creationflags: int = 0,
                 env_overrides: dict[str, str] | None = None, max_line: int = MAX_LINE) -> None:
        if not argv or not all(isinstance(arg, str) and arg for arg in argv):
            raise ValueError("Expected a non-empty argument array")
        if type(max_line) is not int or not 1 <= max_line <= 2 * MAX_LINE:
            raise ValueError("Invalid transport message size limit")
        self.argv = list(argv)
        self.cwd = cwd
        self.jsonrpc = jsonrpc
        self.max_line = max_line
        self.creationflags = creationflags
        if env_overrides is not None and (not isinstance(env_overrides, dict) or any(
                not isinstance(key, str) or not key or "=" in key or "\x00" in key
                or not isinstance(value, str) or "\x00" in value for key, value in env_overrides.items())):
            raise ValueError("Invalid provider environment override")
        self.env_overrides = dict(env_overrides or {})
        self.events: queue.Queue[dict[str, Any]] = BoundedEventQueue(maxsize=1024)
        self._pending: dict[int | str, queue.Queue[dict[str, Any] | _ConnectionFailure]] = {}
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._close_lock = threading.Lock()
        self._next_id = 0
        self._closed = False
        self._stderr_lock = threading.Lock()
        self._stderr_tail = b""
        self._stderr_thread: threading.Thread | None = None
        self.process: subprocess.Popen[bytes] | None = None

    def start(self) -> None:
        with self._lock:
            if self._closed:
                raise TransportError("Transport is closed")
            if self.process is not None:
                raise TransportError("Transport has already been started")
            child_env = None
            if self.env_overrides:
                child_env = os.environ.copy()
                child_env.update(self.env_overrides)
            self.process = subprocess.Popen(self.argv, cwd=self.cwd, stdin=subprocess.PIPE,
                                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                            shell=False, bufsize=0, creationflags=self.creationflags, env=child_env)
            assert self.process.stdout is not None
            # Keep writes unbuffered; only wrap stdout, and retain the wrapper
            # as the process stream so the normal close path owns it.
            self.process.stdout = io.BufferedReader(self.process.stdout, buffer_size=8192)
        self._stderr_thread = threading.Thread(target=self._read_stderr, daemon=True, name="cof-ai-rpc-stderr")
        self._stderr_thread.start()
        threading.Thread(target=self._read, daemon=True, name="cof-ai-rpc-reader").start()

    def _read_stderr(self) -> None:
        assert self.process is not None and self.process.stderr is not None
        try:
            while True:
                chunk = self.process.stderr.read(1024)
                if not chunk:
                    return
                with self._stderr_lock:
                    self._stderr_tail = (self._stderr_tail + chunk)[-4096:]
        except (OSError, ValueError):
            return

    def _diagnostic(self) -> str:
        with self._stderr_lock:
            value = self._stderr_tail.decode("utf-8", errors="replace")
        value = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", value)
        value = re.sub(r"(?i)\b(bearer)\s+\S+", r"\1 [redacted]", value)
        value = re.sub(r"(?i)\b(api[_ -]?key|authorization|token|password)(\s*[:=]\s*)\S+", r"\1\2[redacted]", value)
        return "".join(char for char in value if char.isprintable() or char in "\n\t").strip()

    def _send(self, message: dict[str, Any]) -> None:
        process = self.process
        if process is None or process.stdin is None or process.poll() is not None:
            raise TransportError("Provider is not running")
        payload = (json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8")
        if len(payload) > self.max_line:
            raise TransportError("Outgoing message exceeds size limit")
        try:
            with self._write_lock:
                # A writer may have waited behind another writer while the
                # reader detected a disconnect. Never start a new write then.
                with self._lock:
                    if self._closed:
                        raise TransportError("Provider connection closed")
                remaining = memoryview(payload)
                while remaining:
                    count = process.stdin.write(remaining)
                    if not count:
                        raise OSError("Provider stdin closed")
                    remaining = remaining[count:]
                process.stdin.flush()
        except (OSError, ValueError) as error:
            raise TransportError("Provider connection closed") from error

    def _envelope(self, **fields: Any) -> dict[str, Any]:
        return {**({"jsonrpc": "2.0"} if self.jsonrpc else {}), **fields}

    def notify(self, method: str, params: dict[str, Any]) -> None:
        self._send(self._envelope(method=method, params=params))

    def reply(self, request_id: int | str, *, result: Any = None, error: dict[str, Any] | None = None) -> None:
        fields = {"id": request_id, "error": error} if error is not None else {"id": request_id, "result": result}
        self._send(self._envelope(**fields))

    def request(self, method: str, params: dict[str, Any], timeout: float = 30.0, *, on_sent: Any = None) -> Any:
        response: queue.Queue[dict[str, Any] | _ConnectionFailure] = queue.Queue(maxsize=1)
        with self._lock:
            if self._closed:
                raise TransportError("Provider connection closed")
            self._next_id += 1
            request_id = self._next_id
            self._pending[request_id] = response
        try:
            self._send(self._envelope(id=request_id, method=method, params=params))
            if on_sent is not None:
                on_sent()
            try:
                message = response.get(timeout=timeout)
            except queue.Empty as error:
                raise TransportError(f"Provider did not respond to {method}; outcome may be unknown") from error
            if isinstance(message, _ConnectionFailure):
                raise TransportError(message.reason)
            if "error" in message:
                raise RemoteRpcError(message["error"])
            if "result" not in message:
                raise TransportError("Provider returned an invalid response")
            return message["result"]
        finally:
            with self._lock:
                self._pending.pop(request_id, None)

    def _read(self) -> None:
        assert self.process is not None and self.process.stdout is not None
        try:
            while True:
                line = self.process.stdout.readline(self.max_line + 1)
                if not line:
                    break
                if len(line) > self.max_line or not line.endswith(b"\n"):
                    raise TransportError("Provider sent an oversized or incomplete message")
                message = json.loads(line.decode("utf-8"))
                if not isinstance(message, dict):
                    raise TransportError("Provider sent an invalid message")
                if "id" in message and (not isinstance(message["id"], (str, int)) or isinstance(message["id"], bool)):
                    raise TransportError("Provider sent an invalid message ID")
                if "id" in message and "method" not in message:
                    with self._lock:
                        pending = self._pending.get(message["id"])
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

    def _fail(self, reason: str) -> None:
        reason = str(reason)[:2048]
        with self._lock:
            if self._closed:
                return
            self._closed = True
            pending = list(self._pending.values())
        for response in pending:
            try:
                response.put_nowait(_ConnectionFailure(reason))
            except queue.Full:
                pass
        event = {"method": "cofai/transport_closed", "params": {"reason": reason, "diagnostic": self._diagnostic()[:4096]}}
        publish_disconnect(self.events, event)

    def close(self) -> None:
        with self._close_lock:
            # Startup can fail on a closed stdin before the stderr reader has
            # collected the provider's explanation. Give it a bounded chance
            # to drain before publishing the one terminal disconnect event.
            if self._stderr_thread is not None and self._stderr_thread is not threading.current_thread():
                self._stderr_thread.join(timeout=0.2)
            self._fail("Provider connection closed")
            process = self.process
            if process is None:
                return
            # Closing a pipe can wait for a concurrent blocked write. Do it
            # off-thread so the process timeout can still be enforced.
            stdin_thread = None
            if process.stdin and not process.stdin.closed:
                def close_stdin() -> None:
                    try:
                        process.stdin.close()
                    except (OSError, ValueError):
                        pass
                stdin_thread = threading.Thread(target=close_stdin, daemon=True, name="cof-ai-stdin-close")
                stdin_thread.start()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=2)
            if stdin_thread is not None:
                stdin_thread.join(timeout=1)
            if process.stdout:
                # A descendant may still hold the pipe open. BufferedReader
                # close can wait for its reader lock, so don't block shutdown.
                def close_stdout() -> None:
                    try:
                        process.stdout.close()
                    except (OSError, ValueError):
                        pass
                stdout_thread = threading.Thread(target=close_stdout, daemon=True, name="cof-ai-stdout-close")
                stdout_thread.start()
                stdout_thread.join(timeout=1)
            if process.stderr:
                process.stderr.close()
