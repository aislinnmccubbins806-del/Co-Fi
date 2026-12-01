"""Experimental trusted bridge to the Rust provider service.

The service owns the provider process. This adapter translates its ordered
events to the hub's existing queue; it never selects permission decisions.
"""
from __future__ import annotations

import queue
import threading
import time
from pathlib import Path
from typing import Any

from .event_queue import BoundedEventQueue as _BoundedEventQueue, publish_disconnect
from .transport import JsonRpcProcess, RemoteRpcError, TransportError, MAX_LINE

_DIAGNOSTICS = {
    "home": "Provider stderr mentioned a possible home directory issue; check provider settings.",
    "authentication": "Provider stderr mentioned an authentication issue; check provider login.",
    "permission": "Provider stderr mentioned an access or permission issue; check provider settings.",
    "network": "Provider stderr mentioned a possible network connection issue.",
    "other": "Provider wrote diagnostic output; details are omitted by the experimental transport.",
}

class RustProviderTransport:
    def __init__(self, service: Path, argv: list[str], cwd: Path, *, jsonrpc: bool = True,
                 env_overrides: dict[str, str] | None = None, protocol: str = "jsonrpc") -> None:
        if not argv or not all(isinstance(arg, str) and arg for arg in argv):
            raise ValueError("Expected a non-empty argument array")
        if env_overrides is not None and (not isinstance(env_overrides, dict) or any(
                not isinstance(key, str) or not key or "=" in key or "\x00" in key
                or not isinstance(value, str) or "\x00" in value for key, value in env_overrides.items())):
            raise ValueError("Invalid provider environment override")
        self.argv, self.cwd = list(argv), cwd
        if protocol not in {"jsonrpc", "claude-stream"}:
            raise ValueError("Invalid provider protocol")
        self.protocol = protocol
        self.jsonrpc = jsonrpc
        self.env_overrides = dict(env_overrides or {})
        self.events: queue.Queue[dict[str, Any]] = _BoundedEventQueue(maxsize=1024)
        # The private wrapper adds fields around an already-bounded provider
        # message, so its frame limit must exceed the provider's own limit.
        self._service = JsonRpcProcess([str(service)], cwd, jsonrpc=False, max_line=2 * MAX_LINE)
        self._condition = threading.Condition()
        self._received = 0
        self._failure: str | None = None
        self._diagnostic = ""
        self._closed = False
        self._started = False
        self._next_sent_tag = 0
        self._sent_callbacks: dict[int, tuple[Any, threading.Event]] = {}
        self._close_lock = threading.Lock()

    def start(self) -> None:
        with self._condition:
            if self._closed or self._started:
                raise TransportError("Transport is closed or already started")
            self._started = True
        try:
            self._service.start()
            threading.Thread(target=self._events, daemon=True, name="cof-ai-rust-provider-events").start()
            result = self._service.request("start", {"executable": self.argv[0], "args": self.argv[1:],
                "cwd": str(self.cwd), "environment": self.env_overrides, "jsonrpc": self.jsonrpc,
                "protocol": self.protocol})
            version = result.get("version") if isinstance(result, dict) else None
            if type(version) is not int or version not in (2, 3) or (self.protocol == "claude-stream" and version < 3):
                raise TransportError("Unsupported Rust provider service; rebuild the Rust backend")
            with self._condition:
                if self._closed or self._failure:
                    raise TransportError(self._failure or "Transport closed during startup")
        except BaseException:
            self.close()
            raise

    def _fail(self, reason: str, diagnostic: str = "") -> None:
        reason, diagnostic = str(reason)[:2048], str(diagnostic)[:4096]
        with self._condition:
            if self._failure is not None:
                return
            self._failure = reason
            self._diagnostic = diagnostic
            self._condition.notify_all()
        event = {"method": "cofai/transport_closed", "params": {"reason": reason, "diagnostic": diagnostic}}
        publish_disconnect(self.events, event)

    def _events(self) -> None:
        try:
            while True:
                record = self._service.events.get()
                if record.get("method") == "cofai/transport_closed":
                    raise TransportError("Rust provider service disconnected")
                if "request_sent" in record:
                    tag = record["request_sent"]
                    if type(tag) is not int or tag < 1:
                        raise TransportError("Invalid Rust provider write acknowledgement")
                    with self._condition:
                        callback = self._sent_callbacks.pop(tag, None)
                    if callback is not None:
                        callback[0]()
                        callback[1].set()
                    continue
                if "closed" in record:
                    category = record.get("diagnostic_category")
                    diagnostic = _DIAGNOSTICS.get(category, "") if isinstance(category, str) else ""
                    self._fail(str(record["closed"]), diagnostic)
                    threading.Thread(target=self._service.close, daemon=True, name="cof-ai-rust-provider-cleanup").start()
                    return
                sequence, message = record.get("sequence"), record.get("event")
                with self._condition:
                    expected = self._received + 1
                if type(sequence) is not int or sequence != expected or not isinstance(message, dict):
                    raise TransportError("Invalid Rust provider event")
                try:
                    self.events.put_nowait(message)
                except queue.Full as error:
                    raise TransportError("Provider event buffer overflow") from error
                self._service.request("ack", {"sequence": sequence}, timeout=10)
                with self._condition:
                    self._received = sequence
                    self._condition.notify_all()
        except Exception as error:
            self._fail(str(error))
            threading.Thread(target=self._service.close, daemon=True, name="cof-ai-rust-provider-cleanup").start()

    def _call(self, method: str, params: dict[str, Any], timeout: float = 30.0) -> Any:
        with self._condition:
            if self._closed or self._failure:
                raise TransportError(self._failure or "Provider connection closed")
        try:
            return self._service.request(method, params, timeout=timeout)
        except RemoteRpcError as error:
            # A service error is not an explicit provider rejection. Provider
            # errors are returned inside the provider's response envelope.
            # A disconnect event can arrive just after the failed request;
            # give its fixed diagnostic category a bounded chance to arrive.
            if error.message.startswith(("provider ", "invalid provider ")):
                with self._condition:
                    self._condition.wait_for(lambda: self._failure is not None or self._closed, timeout=0.6)
                    diagnostic = self._diagnostic
            else:
                diagnostic = ""
            raise TransportError(f"{error.message}: {diagnostic}" if diagnostic else error.message) from error
        except TransportError as error:
            # A lost service response is never retried: a write may have run.
            self._fail(str(error))
            threading.Thread(target=self._service.close, daemon=True, name="cof-ai-rust-provider-cleanup").start()
            raise

    def request(self, method: str, params: dict[str, Any], timeout: float = 30.0, *, on_sent: Any = None) -> Any:
        if not 0 < timeout <= 3600:
            raise ValueError("Invalid provider timeout")
        deadline = time.monotonic() + timeout
        request = {"method": method, "body": params, "timeout_ms": max(1, int(timeout * 1000))}
        sent_event = None
        tag = None
        if on_sent is not None:
            with self._condition:
                self._next_sent_tag += 1
                tag = self._next_sent_tag
                sent_event = threading.Event()
                self._sent_callbacks[tag] = (on_sent, sent_event)
            request["sent_tag"] = tag
        try:
            result = self._call("request", request, timeout + 2)
            if sent_event is not None and not sent_event.wait(max(0, deadline - time.monotonic())):
                self._fail("Provider write acknowledgement missing; outcome may be unknown")
                raise TransportError("Provider write acknowledgement missing; outcome may be unknown")
        finally:
            if tag is not None:
                with self._condition:
                    self._sent_callbacks.pop(tag, None)
        message = self._ordered_response(result, deadline)
        if "error" in message:
            raise RemoteRpcError(message["error"])
        if "result" not in message:
            raise TransportError("Provider returned an invalid response")
        return message["result"]

    def _ordered_response(self, result: Any, deadline: float) -> dict[str, Any]:
        if (not isinstance(result, dict) or type(result.get("after_event")) is not int
                or result["after_event"] < 0 or not isinstance(result.get("message"), dict)):
            self._fail("Invalid Rust provider response")
            raise TransportError("Invalid Rust provider response")
        with self._condition:
            while self._received < result["after_event"] and not self._failure and not self._closed:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self._fail("Provider event ordering timed out; outcome may be unknown")
                    raise TransportError("Provider event ordering timed out; outcome may be unknown")
                self._condition.wait(remaining)
            if self._failure or self._closed:
                raise TransportError(self._failure or "Provider connection closed")
        return result["message"]

    def notify(self, method: str, params: dict[str, Any]) -> None:
        self._call("notify", {"method": method, "body": params})

    def reply(self, request_id: int | str, *, result: Any = None, error: dict[str, Any] | None = None) -> None:
        params = {"request_id": request_id, "error": error} if error is not None else {"request_id": request_id, "result": result}
        self._call("reply", params)

    def close(self) -> None:
        with self._close_lock:
            with self._condition:
                if self._closed:
                    return
                self._closed = True
                self._condition.notify_all()
            if self._service.process is not None:
                try:
                    self._service.request("close", {}, timeout=4)
                except TransportError:
                    pass
            self._service.close()
