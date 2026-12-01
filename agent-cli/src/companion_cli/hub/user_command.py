"""One explicitly user-submitted command, executed by the Rust command service.

Only the trusted UI may call start. Provider text must never be forwarded as a
user-origin command. The backend remains owned by the session, not this runner.
"""
from __future__ import annotations

import codecs
import io
import threading
import time
from typing import Any, Callable

from .transport import RemoteRpcError

MAX_OUTPUT_BYTES = 256 * 1024
TIMEOUT_MS = 300_000
CHUNK_BYTES = 8192


class UserCommandRun:
    def __init__(self, backend_factory: Callable[[], Any], session: str,
                 emit: Callable[[dict[str, Any]], None], fatal: Callable[[str], None]) -> None:
        self._backend_factory, self._session = backend_factory, session
        self._emit, self._fatal = emit, fatal
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._active = False
        self._closed = False
        self._stdout = bytearray()
        self._stderr = bytearray()
        self._outcome: dict[str, Any] | None = None
        self._truncated = False

    def start(self, argv: list[str], *, timeout_ms: int = TIMEOUT_MS) -> None:
        """Submit direct arguments from the user, without inserting a shell."""
        if (not isinstance(argv, list) or not argv or len(argv) > 128
                or not all(isinstance(item, str) and "\0" not in item and len(item) <= 8192 for item in argv)
                or not argv[0]):
            raise ValueError("Expected a non-empty command argument list")
        if type(timeout_ms) is not int or not 1_000 <= timeout_ms <= 3_600_000:
            raise ValueError("Command timeout must be between 1 and 3600 seconds")
        args = list(argv)
        with self._lock:
            if self._closed:
                raise RuntimeError("User command runner is closed")
            if self._active:
                raise RuntimeError("A user command is already active")
            self._active = True
            self._cancel.clear()
            self._stdout.clear()
            self._stderr.clear()
            self._outcome = None
            self._truncated = False
            try:
                threading.Thread(target=self._run, args=(args, timeout_ms), daemon=True,
                                 name=f"{self._session}-user-command").start()
            except BaseException:
                self._active = False
                raise

    def cancel(self) -> None:
        """Request cancellation; the actual result is reported separately."""
        with self._lock:
            if not self._active:
                raise ValueError("No user command is active")
            if self._cancel.is_set():
                raise ValueError("Cancellation is already requested")
            self._cancel.set()

    def close(self) -> None:
        """Prevent further submissions and request cancellation if active."""
        with self._lock:
            self._closed = True
            if self._active:
                self._cancel.set()

    def snapshot(self) -> dict[str, Any]:
        """Return bounded retained bytes and the observed outcome, if any."""
        with self._lock:
            return {"active": self._active, "stdout": bytes(self._stdout), "stderr": bytes(self._stderr),
                    "outcome": dict(self._outcome) if self._outcome is not None else None,
                    "truncated": self._truncated}

    def _finished(self, outcome: dict[str, Any], truncated: bool) -> None:
        with self._lock:
            self._outcome = dict(outcome)
            self._truncated = truncated
        self._emit({"type": "user_command_finished", "outcome": dict(outcome), "truncated": truncated})

    def _run(self, argv: list[str], timeout_ms: int) -> None:
        backend = None
        proposal_id = None
        observed_outcome = None
        final_event_attempted = False
        truncated = False
        started = False
        cancel_sent = False
        mutation_attempted = False
        offsets = {"stdout": 0, "stderr": 0}
        decoders = {stream: io.IncrementalNewlineDecoder(codecs.getincrementaldecoder("utf-8")(errors="replace"),
                                                         translate=True) for stream in offsets}
        try:
            if self._cancel.is_set():
                self._finished({"kind": "not_started"}, False)
                return
            backend = self._backend_factory()
            if self._cancel.is_set():
                self._finished({"kind": "not_started"}, False)
                return
            proposal = {"version": 1, "argv": argv, "cwd": ".", "timeout_ms": timeout_ms,
                        "output_limit_bytes": MAX_OUTPUT_BYTES}
            mutation_attempted = True
            try:
                submitted = backend.propose_user(self._session, proposal)
            except RemoteRpcError as error:
                mutation_attempted = False
                self._emit({"type": "user_command_error", "message": f"Command proposal rejected: {error.message[:200]}",
                            "rejected_before_start": True})
                return
            proposal_id = submitted.get("id")
            if type(proposal_id) is not int or proposal_id <= 0 or submitted.get("status") != "approved":
                raise RuntimeError("User command proposal was not confirmed")
            if self._cancel.is_set():
                backend.withdraw(self._session, proposal_id)
                self._finished({"kind": "not_started"}, False)
                return
            launched = backend.start_command(self._session, proposal_id)
            if (launched.get("state") != "launch_requested" or type(launched.get("proposal_id")) is not int
                    or launched.get("proposal_id") != proposal_id):
                raise RuntimeError("User command launch was not confirmed")
            while True:
                status = backend.command_status(self._session, proposal_id)
                state = status.get("state")
                if state not in ("launching", "running", "finished") or type(status.get("truncated")) is not bool:
                    raise RuntimeError("Invalid user command status")
                counts = {stream: status.get(f"{stream}_bytes") for stream in offsets}
                if (any(type(value) is not int or value < offsets[stream] or value > MAX_OUTPUT_BYTES
                        for stream, value in counts.items()) or sum(counts.values()) > MAX_OUTPUT_BYTES):
                    raise RuntimeError("Invalid user command output size")
                if state == "running" and not started:
                    started = True
                    self._emit({"type": "user_command_started"})
                for stream, count in counts.items():
                    while offsets[stream] < count:
                        limit = min(CHUNK_BYTES, count - offsets[stream])
                        result = backend.command_output(self._session, proposal_id, stream, offsets[stream], limit)
                        data = result.get("bytes")
                        if (not isinstance(data, list) or not data or len(data) > limit
                                or any(type(value) is not int or not 0 <= value <= 255 for value in data)
                                or type(result.get("next_offset")) is not int
                                or result.get("next_offset") != offsets[stream] + len(data)):
                            raise RuntimeError("Invalid user command output chunk")
                        chunk = bytes(data)
                        offsets[stream] += len(chunk)
                        with self._lock:
                            (self._stdout if stream == "stdout" else self._stderr).extend(chunk)
                        text = decoders[stream].decode(chunk)
                        if text:
                            self._emit({"type": "user_command_output", "stream": stream, "text": text})
                truncated = status["truncated"]
                if state == "finished":
                    outcome = status.get("outcome")
                    if not isinstance(outcome, dict) or outcome.get("kind") not in {"exited", "cancelled", "timed_out", "start_failed", "unknown"}:
                        raise RuntimeError("Invalid user command outcome")
                    if outcome["kind"] == "exited" and type(outcome.get("detail")) is not int:
                        raise RuntimeError("Invalid user command exit code")
                    observed_outcome = dict(outcome)
                    for stream, decoder in decoders.items():
                        text = decoder.decode(b"", final=True)
                        if text:
                            self._emit({"type": "user_command_output", "stream": stream, "text": text})
                    # Release is a mutation. If its response is lost, do not
                    # repeat it; preserve the observed outcome and stop session.
                    backend.release_command(self._session, proposal_id)
                    final_event_attempted = True
                    self._finished(observed_outcome, truncated)
                    return
                if self._cancel.is_set() and not cancel_sent:
                    # Once sent, never repeat: a lost response is ambiguous.
                    cancel_sent = True
                    try:
                        result = backend.cancel_command(self._session, proposal_id)
                    except Exception:
                        # The command can exit naturally between status and
                        # cancellation. Only an observed finished state makes
                        # this race safe; never repeat the cancellation.
                        after = backend.command_status(self._session, proposal_id)
                        if after.get("state") != "finished":
                            raise
                        continue
                    if result.get("state") != "cancellation_requested":
                        raise RuntimeError("Cancellation was not confirmed")
                    self._emit({"type": "user_command_cancel_requested"})
                time.sleep(0.05)
        except Exception:
            if not mutation_attempted:
                self._emit({"type": "user_command_error", "message": "User command backend is unavailable"})
                return
            if observed_outcome is not None:
                with self._lock:
                    self._outcome = dict(observed_outcome)
                    self._truncated = truncated
                if not final_event_attempted:
                    try:
                        self._emit({"type": "user_command_finished", "outcome": dict(observed_outcome), "truncated": truncated})
                    except Exception:
                        pass
            try:
                self._emit({"type": "user_command_error", "message": "User command outcome or cleanup is uncertain; session stopped"})
            finally:
                self._fatal("User command outcome or cleanup is uncertain")
        finally:
            with self._lock:
                self._active = False
