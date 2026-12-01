"""ACP terminal request translation for one trusted provider session.

The caller must execute these methods off the UI/event-reader thread and send
the returned response to the matching provider request. The hub advertises it
only for explicitly opted-in sessions. It grants no provider or OS permissions.
"""
from __future__ import annotations

import threading
import time
import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .rust_command_backend import RustCommandBackend
from .transport import RemoteRpcError, TransportError


class TerminalStartFailed(RuntimeError):
    """The backend observed that process creation failed; no exit code exists."""

MAX_TERMINAL_OUTPUT = 65_536
DEFAULT_TIMEOUT_MS = 300_000
MAX_PENDING_TERMINALS = 64


@dataclass(frozen=True)
class TerminalProposal:
    proposal_id: int
    status: str
    argv: tuple[str, ...]
    cwd: str
    output_limit_bytes: int
    env_names: tuple[str, ...] = ()
    env_values: tuple[tuple[str, str], ...] = field(default=(), repr=False)
    input_pipe: bool = False


@dataclass(frozen=True)
class InputProposal:
    input_id: int
    status: str
    byte_count: int


@dataclass
class _Terminal:
    status: str
    output_limit_bytes: int
    input_pipe: bool = False
    inputs: dict[int, str] = field(default_factory=dict)
    input_digests: dict[int, tuple[int, bytes]] = field(default_factory=dict, repr=False)


def _decode_review(value: str) -> bytes:
    """Decode the Rust gate's printable byte escapes without terminal effects."""
    result = bytearray()
    index = 0
    while index < len(value):
        char = value[index]
        if not 32 <= ord(char) <= 126:
            raise ValueError("Invalid input review encoding")
        if char != "\\":
            result.append(ord(char))
            index += 1
            continue
        index += 1
        if index >= len(value):
            raise ValueError("Invalid input review encoding")
        escaped = value[index]
        if escaped in ("\\", "n", "r", "t"):
            result.append({"\\": 92, "n": 10, "r": 13, "t": 9}[escaped])
            index += 1
        elif escaped == "x" and index + 2 < len(value) and all(c in "0123456789ABCDEF" for c in value[index + 1:index + 3]):
            result.append(int(value[index + 1:index + 3], 16))
            index += 3
        else:
            raise ValueError("Invalid input review encoding")
    return bytes(result)


class AcpTerminalBridge:
    """Map ACP requests to a single session's private Rust backend."""

    def __init__(self, backend: RustCommandBackend, session: str, provider_session_id: str,
                 workspace: Path, *, input_pipe: bool = False) -> None:
        if not isinstance(provider_session_id, str) or not provider_session_id:
            raise ValueError("A provider-confirmed session ID is required")
        if type(input_pipe) is not bool:
            raise ValueError("Input pipe opt-in must be a boolean")
        self.backend = backend
        self.session = session
        self.provider_session_id = provider_session_id
        self._input_pipe = input_pipe
        self.workspace = Path(workspace).resolve(strict=True)
        if not self.workspace.is_dir():
            raise ValueError("Workspace must be a directory")
        self._lock = threading.RLock()
        self._terminals: dict[int, _Terminal] = {}
        self._closed = threading.Event()

    def _check_session(self, params: dict[str, Any]) -> None:
        if self._closed.is_set():
            raise RuntimeError("Terminal bridge is closed")
        if not isinstance(params, dict) or params.get("sessionId") != self.provider_session_id:
            raise ValueError("Terminal request belongs to another session")

    def propose(self, params: dict[str, Any]) -> TerminalProposal:
        """Validate and submit an agent-origin request; never pretend it ran."""
        self._check_session(params)
        command = params.get("command")
        args = params.get("args", [])
        env = params.get("env", [])
        cwd = params.get("cwd")
        output_limit = params.get("outputByteLimit")
        if params.get("interactive") is not None and params.get("interactive") is not False:
            raise ValueError("Interactive terminal commands are not supported")
        if not isinstance(command, str) or not command or not isinstance(args, list):
            raise ValueError("Invalid terminal command or arguments")
        if env is None:
            env = []
        if (not isinstance(env, list) or any(not isinstance(item, dict) or set(item) != {"name", "value"}
                or not isinstance(item["name"], str) or not isinstance(item["value"], str) for item in env)):
            raise ValueError("Invalid terminal environment overrides")
        # Retain the same immutable-value snapshot for backend submission and
        # later explicit review, independent of the incoming request object.
        env = [{"name": item["name"], "value": item["value"]} for item in env]
        if env:
            capabilities = self.backend.capabilities
            versions = capabilities.get("proposal_versions") if isinstance(capabilities, dict) else None
            if not isinstance(versions, list) or 2 not in versions:
                raise ValueError("Rust backend needs rebuilding to support terminal environment overrides")
        if cwd is None:
            cwd = "."
        if not isinstance(cwd, str):
            raise ValueError("Invalid terminal working directory")
        if output_limit is None:
            output_limit = MAX_TERMINAL_OUTPUT
        if type(output_limit) is not int or output_limit < 0:
            raise ValueError("Invalid terminal output limit")
        effective_limit = min(output_limit, MAX_TERMINAL_OUTPUT)
        document = {"version": 2 if env else 1, "argv": [command, *args], "cwd": cwd,
                    "timeout_ms": DEFAULT_TIMEOUT_MS,
                    "output_limit_bytes": max(1024, effective_limit)}
        if env:
            document["env"] = [{"name": item["name"], "value": item["value"]} for item in env]
        with self._lock:
            self._check_session(params)
            if len(self._terminals) >= MAX_PENDING_TERMINALS:
                raise RuntimeError("Too many outstanding terminal requests")
            try:
                if self._input_pipe:
                    result = self.backend.propose_agent_with_input(self.session, document)
                else:
                    result = self.backend.propose_agent(self.session, document)
            except RemoteRpcError as error:
                # An explicit proposal rejection happens before a command is
                # launched. Lost or ambiguous replies still fail the session.
                raise ValueError(f"Command proposal rejected: {error.message[:200]}") from error
            proposal_id, status = result.get("id"), result.get("status")
            if type(proposal_id) is not int or proposal_id <= 0 or status not in ("pending", "approved", "denied"):
                raise RuntimeError("Invalid backend proposal response")
            if status != "denied":
                self._terminals[proposal_id] = _Terminal(status, effective_limit, self._input_pipe)
            # Inspection comes from the authoritative Rust validation, not the
            # provider's path spelling. Denied proposals have no retained entry.
            if status != "denied":
                inspected = self.backend.inspect(self.session, proposal_id)
                preview_argv = inspected.get("argv")
                preview_cwd = inspected.get("cwd")
                preview_env = inspected.get("env_names", [])
                if (not isinstance(preview_argv, list) or not all(isinstance(value, str) for value in preview_argv)
                        or not isinstance(preview_cwd, str) or not isinstance(preview_env, list)
                        or inspected.get("input_pipe", False) is not self._input_pipe
                        or preview_env != [item["name"] for item in env]):
                    raise RuntimeError("Invalid backend command preview")
                argv = tuple(preview_argv)
                cwd = preview_cwd
            else:
                argv = tuple([command, *args])
                preview_env = []
            values = tuple((item["name"], item["value"]) for item in env) if status != "denied" else ()
            return TerminalProposal(proposal_id, status, argv, cwd, effective_limit, tuple(preview_env), values, self._input_pipe)

    def decide(self, proposal_id: int, *, allow: bool) -> None:
        with self._lock:
            terminal = self._terminals.get(proposal_id)
            if self._closed.is_set() or terminal is None or terminal.status != "pending":
                raise ValueError("Unknown or no longer pending terminal proposal")
            # If the reply is lost, the backend may already have applied the
            # decision. Never allow an ambiguous response to be replayed.
            terminal.status = "decision_unknown"
            self.backend.decide(self.session, proposal_id, allow)
            if allow:
                terminal.status = "approved"
            else:
                del self._terminals[proposal_id]

    def start(self, proposal_id: int) -> str:
        """Start only an approved proposal and return its session-scoped ID."""
        with self._lock:
            terminal = self._terminals.get(proposal_id)
            if self._closed.is_set() or terminal is None or terminal.status != "approved":
                raise ValueError("Terminal proposal is not approved")
            # A lost response can mean the worker was already launched.
            # Disallow retries even if the backend call fails or is malformed.
            terminal.status = "start_unknown"
            if terminal.input_pipe:
                result = self.backend.start_command_with_input(self.session, proposal_id)
            else:
                result = self.backend.start_command(self.session, proposal_id)
            if result.get("state") != "launch_requested" or result.get("proposal_id") != proposal_id:
                raise RuntimeError("Invalid backend launch response; outcome may be unknown")
            terminal.status = "started"
            return str(proposal_id)

    def withdraw(self, proposal_id: int) -> None:
        """Withdraw one unstarted request; never treat a running one as withdrawn."""
        with self._lock:
            terminal = self._terminals.get(proposal_id)
            if self._closed.is_set() or terminal is None or terminal.status not in ("pending", "approved"):
                raise ValueError("Unknown or already started terminal proposal")
            terminal.status = "withdrawal_unknown"
            self.backend.withdraw(self.session, proposal_id)
            del self._terminals[proposal_id]

    def _running_id(self, params: dict[str, Any]) -> tuple[int, _Terminal]:
        self._check_session(params)
        value = params.get("terminalId")
        if not isinstance(value, str) or not value.isascii() or not value.isdecimal() or len(value) > 20:
            raise ValueError("Invalid terminal ID")
        proposal_id = int(value)
        terminal = self._terminals.get(proposal_id)
        if terminal is None or terminal.status != "started":
            raise ValueError("Unknown terminal in this session")
        return proposal_id, terminal

    def propose_input(self, params: dict[str, Any]) -> InputProposal:
        """Submit sensitive bytes as an agent request, never as user input."""
        # ACP can request input immediately after create returns, while the
        # worker is still starting. Do not hold the bridge lock while waiting:
        # kill, release, and shutdown must remain able to make progress.
        deadline = time.monotonic() + 10
        while True:
            with self._lock:
                run_id, terminal = self._running_id(params)
                if not terminal.input_pipe:
                    raise ValueError("This terminal has no writable input pipe")
                status = self.backend.command_status(self.session, run_id).get("state")
            if status == "running":
                break
            if status == "finished":
                raise ValueError("Terminal exited before input could be submitted")
            if status != "launching":
                raise RuntimeError("Invalid terminal startup state")
            if time.monotonic() >= deadline or self._closed.wait(0.02):
                raise RuntimeError("Terminal input startup could not be confirmed")
        with self._lock:
            run_id, terminal = self._running_id(params)
            value = params.get("input")
            if not terminal.input_pipe:
                raise ValueError("This terminal has no writable input pipe")
            if not isinstance(value, str):
                raise ValueError("Terminal input must be text")
            try:
                encoded = value.encode("utf-8")
                byte_count = len(encoded)
            except UnicodeEncodeError as exc:
                raise ValueError("Terminal input must be valid UTF-8") from exc
            if not 1 <= byte_count <= 8192:
                raise ValueError("Terminal input must be between 1 and 8192 UTF-8 bytes")
            result = self.backend.propose_input(self.session, run_id, value)
            input_id, status = result.get("input_id"), result.get("state")
            if type(input_id) is not int or input_id <= 0 or status not in ("pending", "approved", "denied") or input_id in terminal.inputs:
                raise RuntimeError("Invalid input proposal response; outcome may be unknown")
            terminal.inputs[input_id] = status
            terminal.input_digests[input_id] = (byte_count, hashlib.sha256(encoded).digest())
            return InputProposal(input_id, status, byte_count)

    def _input_request(self, params: dict[str, Any], input_id: int) -> tuple[int, _Terminal, str]:
        run_id, terminal = self._running_id(params)
        if type(input_id) is not int or input_id not in terminal.inputs:
            raise ValueError("Unknown input request for this terminal")
        return run_id, terminal, terminal.inputs[input_id]

    def review_input(self, params: dict[str, Any], input_id: int) -> str:
        """Return sensitive escaped text only to an explicit review path."""
        with self._lock:
            run_id, terminal, state = self._input_request(params, input_id)
            if state != "pending":
                raise ValueError("Input request is not pending review")
            result = self.backend.review_input(self.session, run_id, input_id)
            rendered, size = result.get("escaped"), result.get("bytes")
            if (result.get("input_id") != input_id or not isinstance(rendered, str)
                    or len(rendered) > 32768 or any(not 32 <= ord(c) <= 126 for c in rendered)
                    or type(size) is not int or not 1 <= size <= 8192):
                raise RuntimeError("Invalid input review response")
            try:
                decoded = _decode_review(rendered)
            except ValueError as exc:
                raise RuntimeError("Invalid input review response") from exc
            if terminal.input_digests.get(input_id) != (size, hashlib.sha256(decoded).digest()) or len(decoded) != size:
                raise RuntimeError("Input review does not match the proposed bytes")
            return rendered

    def decide_input(self, params: dict[str, Any], input_id: int, *, allow: bool) -> None:
        if type(allow) is not bool:
            raise ValueError("An explicit input decision is required")
        with self._lock:
            run_id, terminal, state = self._input_request(params, input_id)
            if state != "pending":
                raise ValueError("Input request is not pending")
            terminal.inputs[input_id] = "decision_unknown"
            result = self.backend.decide_input(self.session, run_id, input_id, allow)
            expected = "approved" if allow else "denied"
            if result.get("state") != expected:
                raise RuntimeError("Invalid input decision response; outcome may be unknown")
            terminal.inputs[input_id] = expected

    def send_input(self, params: dict[str, Any], input_id: int) -> str:
        with self._lock:
            run_id, terminal, state = self._input_request(params, input_id)
            if state != "approved":
                raise ValueError("Input request is not approved")
            terminal.inputs[input_id] = "send_unknown"
            result = self.backend.send_input(self.session, run_id, input_id)
            state = result.get("state")
            if state not in ("queued", "unknown"):
                raise RuntimeError("Invalid input delivery response; outcome may be unknown")
            terminal.inputs[input_id] = state
            return state

    def input_status(self, params: dict[str, Any], input_id: int) -> str:
        with self._lock:
            run_id, terminal, old = self._input_request(params, input_id)
            if old in ("decision_unknown", "send_unknown", "withdrawal_unknown", "ack_unknown"):
                raise RuntimeError("Input request outcome is uncertain; close the session")
            state = self.backend.input_status(self.session, run_id, input_id).get("state")
            allowed = {"pending": {"pending", "invalidated"}, "approved": {"approved", "invalidated"},
                       "queued": {"queued", "pipe_written", "unknown"}, "pipe_written": {"pipe_written"},
                       "denied": {"denied"}, "withdrawn": {"withdrawn"},
                       "invalidated": {"invalidated"}, "unknown": {"unknown"}}
            if state not in allowed.get(old, set()):
                raise RuntimeError("Invalid input status response")
            terminal.inputs[input_id] = state
            return state

    def withdraw_input(self, params: dict[str, Any], input_id: int) -> None:
        with self._lock:
            run_id, terminal, state = self._input_request(params, input_id)
            if state not in ("pending", "approved"):
                raise ValueError("Input request cannot be withdrawn")
            terminal.inputs[input_id] = "withdrawal_unknown"
            result = self.backend.withdraw_input(self.session, run_id, input_id)
            if result.get("state") != "withdrawn":
                raise RuntimeError("Invalid input withdrawal response; outcome may be unknown")
            terminal.inputs[input_id] = "withdrawn"

    def acknowledge_input(self, params: dict[str, Any], input_id: int) -> None:
        with self._lock:
            run_id, terminal, state = self._input_request(params, input_id)
            if state not in ("pipe_written", "denied", "withdrawn", "invalidated", "unknown"):
                raise ValueError("Input request is not finished")
            terminal.inputs[input_id] = "ack_unknown"
            if self.backend.acknowledge_input(self.session, run_id, input_id) != {}:
                raise RuntimeError("Invalid input acknowledgement; outcome may be unknown")
            del terminal.inputs[input_id]
            terminal.input_digests.pop(input_id, None)

    @staticmethod
    def _exit_status(outcome: object) -> tuple[dict[str, Any], str | None]:
        """Translate only observed outcomes without inventing a process code."""
        if not isinstance(outcome, dict):
            raise RuntimeError("Terminal outcome is unavailable")
        kind = outcome.get("kind")
        if kind == "exited" and type(outcome.get("detail")) is int:
            return {"exitCode": outcome["detail"] & 0xffffffff, "signal": None}, None
        if kind in {"cancelled", "timed_out"}:
            return {"exitCode": None, "signal": None}, kind
        if kind == "start_failed" and isinstance(outcome.get("detail"), str):
            raise TerminalStartFailed("Terminal command failed to start")
        raise RuntimeError("Terminal ended without an observed process status")

    def output(self, params: dict[str, Any]) -> dict[str, Any]:
        """Return bounded combined output and only a real observed exit code."""
        with self._lock:
            proposal_id, terminal = self._running_id(params)
            status = self.backend.command_status(self.session, proposal_id)
            if status.get("state") not in ("launching", "running", "finished"):
                raise RuntimeError("Invalid backend command state")
            stdout_count, stderr_count = status.get("stdout_bytes"), status.get("stderr_bytes")
            if any(type(value) is not int or value < 0 for value in (stdout_count, stderr_count)):
                raise RuntimeError("Invalid backend output size")
            count = stdout_count + stderr_count
            limit = min(count, terminal.output_limit_bytes)
            chunks = bytearray()
            while len(chunks) < limit:
                part = self.backend.command_output(self.session, proposal_id, "combined", len(chunks),
                                                   min(8192, limit - len(chunks)))
                data = part.get("bytes")
                if not isinstance(data, list) or not data or len(data) > limit - len(chunks) or any(type(value) is not int or not 0 <= value <= 255 for value in data):
                    raise RuntimeError("Invalid backend output chunk")
                chunks.extend(data)
            truncated = bool(status.get("truncated")) or count > terminal.output_limit_bytes
            outcome = status.get("outcome") if status.get("state") == "finished" else None
            exit_status = None
            outcome_kind = None
            if status["state"] == "finished":
                exit_status, outcome_kind = self._exit_status(outcome)
            result = {"output": bytes(chunks).decode("utf-8", errors="replace"), "truncated": truncated,
                      "exitStatus": exit_status}
            if outcome_kind is not None:
                result["_meta"] = {"cofai": {"outcome": outcome_kind}}
            return result

    def wait_for_exit(self, params: dict[str, Any], *, poll_interval: float = 0.05) -> dict[str, Any]:
        """Wait off-thread for an actual exit; cancellation is not completion."""
        while not self._closed.is_set():
            with self._lock:
                proposal_id, _ = self._running_id(params)
                status = self.backend.command_status(self.session, proposal_id)
            if status.get("state") == "finished":
                result, outcome_kind = self._exit_status(status.get("outcome"))
                if outcome_kind is not None:
                    result["_meta"] = {"cofai": {"outcome": outcome_kind}}
                return result
            if status.get("state") not in ("launching", "running"):
                raise RuntimeError("Unknown backend command state")
            self._closed.wait(poll_interval)
        raise RuntimeError("Terminal bridge closed before an exit was observed")

    def kill(self, params: dict[str, Any], *, timeout: float = 10.0) -> None:
        """Request termination and return only after an observed outcome."""
        with self._lock:
            proposal_id, _ = self._running_id(params)
            status = self.backend.command_status(self.session, proposal_id)
            if status.get("state") in ("launching", "running"):
                try:
                    self.backend.cancel_command(self.session, proposal_id)
                except TransportError:
                    status = self.backend.command_status(self.session, proposal_id)
                    if status.get("state") != "finished":
                        raise
        deadline = time.monotonic() + timeout
        while status.get("state") != "finished":
            if status.get("state") not in ("launching", "running"):
                raise RuntimeError("Unknown backend command state during kill")
            remaining = deadline - time.monotonic()
            if remaining <= 0 or self._closed.wait(min(0.05, max(0.0, remaining))):
                raise RuntimeError("Terminal kill could not confirm process termination")
            with self._lock:
                self._running_id(params)
                status = self.backend.command_status(self.session, proposal_id)
        try:
            self._exit_status(status.get("outcome"))
        except TerminalStartFailed:
            # No process started, so there is nothing left to stop.
            pass

    def release(self, params: dict[str, Any], *, timeout: float = 10.0) -> None:
        """Stop an active terminal, observe the runner finish, then free it.

        This must run away from the provider event reader. A cancellation
        request is not proof of termination, so an unobserved outcome is an
        error rather than a successful release.
        """
        with self._lock:
            proposal_id, terminal = self._running_id(params)
            terminal.status = "releasing"
        release_requested = False
        try:
            status = self.backend.command_status(self.session, proposal_id)
            if status.get("state") in ("launching", "running"):
                try:
                    self.backend.cancel_command(self.session, proposal_id)
                except TransportError:
                    # The process can exit between status and cancellation.
                    # Confirm that case instead of guessing cancellation worked.
                    status = self.backend.command_status(self.session, proposal_id)
                    if status.get("state") != "finished":
                        raise
            deadline = time.monotonic() + timeout
            while status.get("state") != "finished":
                if status.get("state") not in ("launching", "running"):
                    raise RuntimeError("Unknown backend command state during release")
                remaining = deadline - time.monotonic()
                if remaining <= 0 or self._closed.wait(min(0.05, max(0.0, remaining))):
                    raise RuntimeError("Terminal release could not confirm process cleanup")
                status = self.backend.command_status(self.session, proposal_id)
            try:
                self._exit_status(status.get("outcome"))
            except TerminalStartFailed:
                # A definite failed start also establishes that no child ran.
                pass
            release_requested = True
            self.backend.release_command(self.session, proposal_id)
            with self._lock:
                if self._terminals.get(proposal_id) is terminal:
                    del self._terminals[proposal_id]
        except BaseException:
            with self._lock:
                if self._terminals.get(proposal_id) is terminal:
                    terminal.status = "release_unknown" if release_requested else "started"
            raise

    def close(self) -> None:
        """Stop new bridge operations; the backend owner must close the process."""
        self._closed.set()


class DeferredAcpTerminalBridge:
    """Resolve a session-bound bridge only when a provider makes a request."""

    def __init__(self, create: Any) -> None:
        self._create = create
        self._lock = threading.Lock()
        self._closed = threading.Event()
        self._bridge: AcpTerminalBridge | None = None

    def _get(self) -> AcpTerminalBridge:
        with self._lock:
            if self._closed.is_set():
                raise RuntimeError("Terminal bridge is closed")
            if self._bridge is None:
                bridge = self._create()
                if self._closed.is_set():
                    bridge.close()
                    raise RuntimeError("Terminal bridge is closed")
                self._bridge = bridge
                if self._closed.is_set():
                    self._bridge = None
                    bridge.close()
                    raise RuntimeError("Terminal bridge is closed")
            return self._bridge

    def propose(self, params: dict[str, Any]) -> TerminalProposal:
        return self._get().propose(params)

    def decide(self, proposal_id: int, *, allow: bool) -> None:
        self._get().decide(proposal_id, allow=allow)

    def start(self, proposal_id: int) -> str:
        return self._get().start(proposal_id)

    def withdraw(self, proposal_id: int) -> None:
        self._get().withdraw(proposal_id)

    def propose_input(self, params: dict[str, Any]) -> InputProposal:
        return self._get().propose_input(params)

    def review_input(self, params: dict[str, Any], input_id: int) -> str:
        return self._get().review_input(params, input_id)

    def decide_input(self, params: dict[str, Any], input_id: int, *, allow: bool) -> None:
        self._get().decide_input(params, input_id, allow=allow)

    def send_input(self, params: dict[str, Any], input_id: int) -> str:
        return self._get().send_input(params, input_id)

    def input_status(self, params: dict[str, Any], input_id: int) -> str:
        return self._get().input_status(params, input_id)

    def withdraw_input(self, params: dict[str, Any], input_id: int) -> None:
        self._get().withdraw_input(params, input_id)

    def acknowledge_input(self, params: dict[str, Any], input_id: int) -> None:
        self._get().acknowledge_input(params, input_id)

    def output(self, params: dict[str, Any]) -> dict[str, Any]:
        return self._get().output(params)

    def wait_for_exit(self, params: dict[str, Any]) -> dict[str, Any]:
        return self._get().wait_for_exit(params)

    def kill(self, params: dict[str, Any]) -> None:
        self._get().kill(params)

    def release(self, params: dict[str, Any]) -> None:
        self._get().release(params)

    def close(self) -> None:
        self._closed.set()
        # Do not wait for a backend that is still starting: _get closes the
        # newly created bridge after observing the flag.
        bridge = self._bridge
        if bridge is not None:
            bridge.close()
