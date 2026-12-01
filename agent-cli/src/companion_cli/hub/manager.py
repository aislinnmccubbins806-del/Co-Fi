"""Asynchronous session ownership and event routing for the terminal hub."""
from __future__ import annotations

import queue
import threading
from dataclasses import dataclass, field
from typing import Any, Callable

from .session_store import validate_session_name
from .event_queue import HubEventQueue
from .transport import TransportError

MAX_PENDING_SESSION_EVENTS = 1024
MAX_FINAL_TEXT_CHARS = 100_000


@dataclass
class Session:
    name: str
    adapter: Any
    provider: str
    status: str = "starting"
    session_id: str | None = None
    events: queue.Queue[dict[str, Any]] = field(default_factory=lambda: HubEventQueue(maxsize=MAX_PENDING_SESSION_EVENTS))
    busy: bool = False
    lock: threading.RLock = field(default_factory=threading.RLock)
    approvals: dict[int | str, dict[str, Any]] = field(default_factory=dict)
    closed: threading.Event = field(default_factory=threading.Event)
    turn_id: str | None = None
    early_completion: dict[str, Any] | None = None
    generation: int = 0
    cancel_pending: bool = False
    cancel_in_flight: bool = False
    on_terminal_failure: Callable[["Session"], None] | None = None
    failure_notified: bool = False
    terminal_coordinator: Any | None = None
    tool_owner: object | None = None


class SessionManager:
    def __init__(self, *, on_terminal_failure: Callable[[Session], None] | None = None) -> None:
        self.sessions: dict[str, Session] = {}
        self._lock = threading.Lock()
        self._closed = False
        self._on_terminal_failure = on_terminal_failure

    @staticmethod
    def _notify_terminal_failure(session: Session) -> None:
        """Schedule one nonblocking cleanup while holding the session lock."""
        if session.failure_notified:
            return
        session.failure_notified = True
        def cleanup() -> None:
            try:
                if session.terminal_coordinator is not None:
                    session.terminal_coordinator.close()
            finally:
                if session.on_terminal_failure is not None:
                    session.on_terminal_failure(session)
        threading.Thread(target=cleanup, daemon=True,
                         name=f"{session.name}-terminal-failure-cleanup").start()

    @staticmethod
    def _clear_requests(session: Session, *, keep_terminals: bool = False) -> None:
        if keep_terminals:
            for request_id, request in tuple(session.approvals.items()):
                if request.get("method") not in ("terminal/create", "_kiro/terminal/write"):
                    session.approvals.pop(request_id, None)
        else:
            session.approvals.clear()
        clear = getattr(session.adapter, "clear_turn_requests", None) if keep_terminals else None
        if clear is None:
            clear = getattr(session.adapter, "clear_pending_requests", None)
        if clear is not None:
            cancelled = clear()
            if keep_terminals and isinstance(cancelled, list) and session.terminal_coordinator is not None:
                for request in cancelled:
                    if not isinstance(request, dict):
                        raise TransportError("Invalid expired terminal request")
                    if session.approvals.get(request.get("id")) is request:
                        session.approvals.pop(request["id"], None)
                    session.terminal_coordinator.cancel(request)

    @staticmethod
    def _emit(session: Session, event: dict[str, Any]) -> bool:
        """Fail the session closed if the UI cannot keep up with its events."""
        with session.lock:
            if session.closed.is_set():
                return False
            if session.status in {"error", "disconnected"}:
                SessionManager._notify_terminal_failure(session)
            try:
                session.events.put_nowait(event)
                return True
            except queue.Full:
                session.status = "disconnected"
                SessionManager._notify_terminal_failure(session)
                session.busy = False
                session.cancel_pending = False
                session.closed.set()
                SessionManager._clear_requests(session)
                while True:
                    try:
                        session.events.get_nowait()
                    except queue.Empty:
                        break
                session.events.put_nowait({"type": "disconnected", "reason": "Session event buffer overflow; some activity was lost"})
        threading.Thread(target=session.adapter.close, daemon=True, name=f"{session.name}-overflow-close").start()
        return False

    def add(self, name: str, factory: Callable[[], Any], provider: str | None = None, *,
            terminal_factory: Callable[[Session], Any] | None = None,
            on_created: Callable[[Session], None] | None = None) -> Session:
        name = validate_session_name(name)
        with self._lock:
            if self._closed:
                raise RuntimeError("Session manager is closed")
            if any(name.casefold() == key.casefold() for key in self.sessions):
                raise ValueError("Session name already exists")
            # Both adapters expose next_event; inferring from that method can
            # silently apply the wrong completion semantics. Require the
            # provider explicitly before constructing anything.
            if provider not in {"codex", "kiro", "claude", "api"}:
                raise ValueError("Explicit supported provider is required")
            adapter = factory()
            kind = provider
            session = Session(name, adapter, kind, on_terminal_failure=self._on_terminal_failure)
            self.sessions[name] = session
            try:
                if on_created is not None:
                    on_created(session)
                if terminal_factory is not None:
                    if kind != "kiro":
                        raise ValueError("Terminal coordinator requires an ACP session")
                    session.terminal_coordinator = terminal_factory(session)
                    if session.terminal_coordinator is None:
                        raise ValueError("Terminal coordinator factory returned no coordinator")
            except BaseException:
                del self.sessions[name]
                # The adapter has not started yet, but may own local resources.
                adapter.close()
                raise
        # Drain concurrently with startup: ACP providers may issue client
        # requests during session creation or history replay.
        try:
            threading.Thread(target=self._events, args=(session,), daemon=True, name=f"{name}-events").start()
            threading.Thread(target=self._start, args=(session,), daemon=True, name=f"{name}-start").start()
        except (RuntimeError, OSError):
            # Resource exhaustion can prevent either worker from starting.
            # Cleanup must not depend on allocating yet another thread.
            with self._lock:
                if self.sessions.get(name) is session:
                    del self.sessions[name]
            try:
                self._close_owned_session(session)
            except Exception:
                pass  # Preserve the original worker-start failure.
            raise
        return session

    def _start(self, session: Session) -> None:
        try:
            identifier = session.adapter.start()
            identifier = identifier or getattr(session.adapter, "session_id", None)
            if not isinstance(identifier, str) or not identifier:
                raise RuntimeError("Provider did not return a session ID")
            if not self._wait_for_prior_events(session):
                return
            with session.lock:
                session.session_id = identifier
                if session.closed.is_set() or session.status in {"disconnected", "error"}:
                    return
                session.status = "ready"
                self._emit(session, {"type": "ready", "session_id": identifier})
        except Exception as error:
            with session.lock:
                if session.closed.is_set() or session.status == "disconnected":
                    return
                session.status = "error"
                self._clear_requests(session)
            self._emit(session, {"type": "error", "message": str(error)})
            threading.Thread(target=session.adapter.close, daemon=True, name=f"{session.name}-start-failed-close").start()
        finally:
            if session.closed.is_set():
                session.adapter.close()

    def send(self, name: str, text: str, *, tool_owner: object | None = None) -> None:
        session = self.sessions[name]
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Message cannot be empty")
        with session.lock:
            if session.tool_owner is not None and session.tool_owner is not tool_owner:
                raise RuntimeError('Session is reserved for an agent tool call; wait for its result')
            if session.cancel_in_flight:
                raise RuntimeError("Wait for the previous cancellation request to finish")
            if session.closed.is_set() or session.status != "ready" or session.busy:
                raise RuntimeError("Session is not ready for another message")
            # Completion and its event are committed under this same lock.
            # A separate UI queue check alone races with that transition.
            if not session.events.empty():
                raise RuntimeError("Still displaying earlier session activity; please send again shortly")
            prepare = getattr(session.adapter, "prepare_prompt", None)
            if prepare is not None:
                prepare()
            session.busy = True
            session.status = "running"
            session.turn_id = None
            session.early_completion = None
            session.cancel_pending = False
            session.generation += 1
            generation = session.generation
        try:
            threading.Thread(target=self._prompt, args=(session, text, generation), daemon=True, name=f"{name}-prompt").start()
        except (RuntimeError, OSError):
            with session.lock:
                session.busy = False
                session.status = "ready"
                abort = getattr(session.adapter, "abort_prepared_prompt", None)
                if abort is not None:
                    try:
                        abort()
                    except Exception:
                        session.status = 'error'
            raise

    @staticmethod
    def _wait_for_prior_events(session: Session) -> bool:
        """Order provider events before a startup or prompt response."""
        transport = getattr(session.adapter, "transport", None)
        if transport is None:
            return True
        barrier = threading.Event()
        while not session.closed.is_set():
            with session.lock:
                if session.status in {"error", "disconnected"}:
                    return False
            try:
                transport.events.put({"method": "cofai/internal_barrier", "_barrier": barrier}, timeout=0.2)
                break
            except queue.Full:
                continue
        else:
            return False
        while not barrier.wait(0.2):
            with session.lock:
                if session.closed.is_set() or session.status in {"error", "disconnected"}:
                    return False
        return True

    @staticmethod
    def _prompt(session: Session, text: str, generation: int) -> None:
        try:
            result = session.adapter.prompt(text)
            if session.provider in {"kiro", "claude", "codex"}:
                # ACP prompt replies and updates arrive on separate transport
                # queues. Put a private marker behind all updates read before
                # the reply, then wait for the event worker to forward them.
                # This prevents announcing completion or accepting another
                # prompt before the final streamed text reaches the inbox.
                if not SessionManager._wait_for_prior_events(session):
                    return
            with session.lock:
                if session.closed.is_set() or session.status in {"disconnected", "error"} or session.generation != generation:
                    return
                if session.provider == "api":
                    detail = result.get("text") if isinstance(result, dict) else None
                    if not isinstance(detail, str) or not detail.strip() or len(detail) > MAX_FINAL_TEXT_CHARS:
                        raise RuntimeError("API did not return a bounded completed text reply")
                    session.busy = False
                    session.cancel_pending = False
                    session.status = "ready"
                    SessionManager._emit(session, {"type": "completed", "final_text": detail,
                                                  "status": "API response received"})
                elif session.provider == "claude":
                    outcome = result.get("outcome") if isinstance(result, dict) else None
                    if outcome not in {"completed", "stopped", "error"}:
                        raise RuntimeError("Claude returned an invalid turn outcome")
                    session.busy = False
                    session.cancel_pending = False
                    session.status = "error" if outcome == "error" else "ready"
                    SessionManager._clear_requests(session)
                    provider_result = result.get("result", {})
                    detail = provider_result.get("result", "") if isinstance(provider_result, dict) else ""
                    if outcome == "error" and (not isinstance(detail, str) or not detail.strip()):
                        reason = provider_result.get("terminal_reason") if isinstance(provider_result, dict) else None
                        subtype = provider_result.get("subtype") if isinstance(provider_result, dict) else None
                        reported = reason if isinstance(reason, str) and reason else subtype
                        detail = f"Claude reported {reported}" if isinstance(reported, str) and reported else "Claude turn failed"
                    if outcome == "completed" and isinstance(detail, str):
                        SessionManager._emit(session, {"type": outcome, "final_text": detail[-MAX_FINAL_TEXT_CHARS:],
                                                      "final_text_truncated": len(detail) > MAX_FINAL_TEXT_CHARS})
                    else:
                        SessionManager._emit(session, {"type": outcome, "message": detail[:2000] if isinstance(detail, str) else ""})
                elif session.provider == "kiro":
                    reason = result.get("stopReason") if isinstance(result, dict) else None
                    session.busy = False
                    session.cancel_pending = False
                    session.status = "ready" if isinstance(reason, str) else "error"
                    SessionManager._clear_requests(session, keep_terminals=session.terminal_coordinator is not None)
                    if not isinstance(reason, str):
                        SessionManager._emit(session, {"type": "error", "message": "Provider did not report a turn outcome"})
                    else:
                        SessionManager._emit(session, {"type": "completed" if reason == "end_turn" else "stopped", "status": reason})
                else:
                    turn = result.get("turn") if isinstance(result, dict) else None
                    turn_id = turn.get("id") if isinstance(turn, dict) else None
                    if not isinstance(turn_id, str) or not turn_id:
                        raise RuntimeError("Codex did not identify the started turn; outcome is unknown")
                    if session.busy and session.turn_id and session.turn_id != turn_id:
                        raise RuntimeError("Codex reported conflicting turn IDs; outcome is unknown")
                    # A completion notification can arrive before the response.
                    if session.busy:
                        session.turn_id = turn_id
                        early = session.early_completion
                        session.early_completion = None
                        if early and early.get("id") == turn_id:
                            SessionManager._finish_codex_turn(session, early)
                    SessionManager._emit(session, {"type": "prompt_response", "result": result})
                failed = session.status == "error"
            if failed:
                threading.Thread(target=session.adapter.close, daemon=True, name=f"{session.name}-turn-failed-close").start()
        except Exception as error:
            with session.lock:
                if session.closed.is_set() or session.status == "disconnected" or session.generation != generation:
                    return
                session.busy = False
                session.status = "error"
                SessionManager._clear_requests(session)
            SessionManager._emit(session, {"type": "error", "message": str(error)})
            threading.Thread(target=session.adapter.close, daemon=True, name=f"{session.name}-turn-failed-close").start()

    @staticmethod
    def _finish_codex_turn(session: Session, turn: dict[str, Any]) -> None:
        """Commit a matched Codex completion while holding the session lock."""
        session.busy = False
        session.cancel_pending = False
        session.turn_id = None
        session.early_completion = None
        SessionManager._clear_requests(session)
        status = turn.get("status")
        if status == "completed":
            session.status = "ready"
            SessionManager._emit(session, {"type": "completed", "status": status})
        elif status == "interrupted":
            session.status = "ready"
            SessionManager._emit(session, {"type": "stopped", "status": status})
        elif status == "failed":
            session.status = "ready"
            error = turn.get("error")
            detail = error.get("message") if isinstance(error, dict) else None
            SessionManager._emit(session, {"type": "error", "message": detail[:2000] if isinstance(detail, str) else "Codex turn failed"})
        else:
            session.status = "error"
            SessionManager._emit(session, {"type": "error", "message": "Codex reported an invalid completed-turn status"})
            threading.Thread(target=session.adapter.close, daemon=True, name=f"{session.name}-turn-status-close").start()

    @staticmethod
    def _events(session: Session) -> None:
        try:
            SessionManager._events_loop(session)
        except Exception as error:
            # Errors while processing an event (not just while reading it)
            # must not leave an apparently active session with no consumer.
            with session.lock:
                if session.closed.is_set() or session.status in {"error", "disconnected"}:
                    return
                session.status = "error"
                session.busy = False
                session.cancel_pending = False
                SessionManager._clear_requests(session)
            SessionManager._emit(session, {"type": "error", "message": str(error)})
            threading.Thread(target=session.adapter.close, daemon=True, name=f"{session.name}-event-failed-close").start()

    @staticmethod
    def _events_loop(session: Session) -> None:
        while not session.closed.is_set():
            try:
                message = session.adapter.next_event(timeout=0.2)
            except queue.Empty:
                with session.lock:
                    if session.status in {"error", "disconnected"}:
                        return
                continue
            except Exception as error:
                with session.lock:
                    if session.closed.is_set():
                        return
                    session.status = "error"
                    session.busy = False
                    session.cancel_pending = False
                    SessionManager._clear_requests(session)
                SessionManager._emit(session, {"type": "error", "message": str(error)})
                session.adapter.close()
                return
            if not isinstance(message, dict):
                continue
            barrier = message.get("_barrier")
            if message.get("method") == "cofai/internal_barrier" and isinstance(barrier, threading.Event):
                barrier.set()
                continue
            method = message.get("method")
            params = message.get("params") if isinstance(message.get("params"), dict) else {}
            if method == "cofai/retired_request_resolved":
                continue
            with session.lock:
                if session.closed.is_set():
                    return
                # An error is terminal for this session. A queued provider
                # request must not become actionable after a failed write or
                # another failure has cleared the pending requests.
                if session.status in {"error", "disconnected"}:
                    threading.Thread(target=session.adapter.close, daemon=True, name=f"{session.name}-failed-close").start()
                    return
                if session.provider == "claude" and method != "cofai/transport_closed":
                    try:
                        translated = session.adapter.translate_event(message)
                    except Exception as error:
                        session.status = "error"
                        session.busy = False
                        SessionManager._clear_requests(session)
                        SessionManager._emit(session, {"type": "error", "message": str(error)})
                        threading.Thread(target=session.adapter.close, daemon=True, name=f"{session.name}-event-close").start()
                        return
                    for item in translated:
                        if item.get("method") == "cofai/claude_permission":
                            session.approvals[item["id"]] = item
                        elif item.get("method") == "cofai/claude_permission_cancelled":
                            session.approvals.pop(item.get("params", {}).get("requestId"), None)
                        SessionManager._emit(session, {"type": "provider_event", "message": item, "replay": session.status == "starting"})
                    continue
                # Notifications for another provider conversation must never
                # become visible or shareable in this session. Requests still
                # go through their adapter's explicit rejection path.
                scope_key = "threadId" if session.provider == "codex" else "sessionId"
                expected = (session.session_id or getattr(session.adapter, "session_id", None)
                            or getattr(session.adapter, "thread_id", None))
                if ("id" not in message and expected and scope_key in params
                        and params[scope_key] != expected):
                    continue
                if "id" not in message:
                    handle = getattr(session.adapter, "handle_notification", None)
                    if handle is not None:
                        handle(message)
                if method == "cofai/transport_closed":
                    session.status = "disconnected"
                    session.busy = False
                    SessionManager._clear_requests(session)
                    SessionManager._emit(session, {"type": "disconnected", "reason": params.get("reason"), "diagnostic": params.get("diagnostic", "")})
                    return
                if session.provider == "kiro" and method == "$/cancel_request":
                    permission = message.get("_cancelled_permission_request")
                    if permission is not None:
                        if not isinstance(permission, dict):
                            raise TransportError("Cannot route cancelled provider permission")
                        request_id = permission.get("id")
                        if session.approvals.get(request_id) is permission:
                            session.approvals.pop(request_id, None)
                            SessionManager._emit(session, {"type": "permission_withdrawn", "request_id": request_id})
                    cancelled = message.get("_cancelled_terminal_request")
                    if cancelled is not None:
                        if not isinstance(cancelled, dict) or session.terminal_coordinator is None:
                            raise TransportError("Cannot route cancelled terminal request")
                        existing = session.approvals.get(cancelled.get("id"))
                        if existing is cancelled:
                            session.approvals.pop(cancelled["id"], None)
                        session.terminal_coordinator.cancel(cancelled)
                    continue
                if (session.provider == "kiro" and method in {"terminal/create", "terminal/output", "terminal/wait_for_exit", "terminal/kill", "terminal/release", "_kiro/terminal/write"}
                        and "id" in message):
                    if (session.terminal_coordinator is None or not expected
                            or params.get("sessionId") != expected):
                        raise TransportError("Cannot route terminal request for this session")
                    session.terminal_coordinator.submit(message)
                    continue
                if method == "serverRequest/resolved" and expected and params.get("threadId") == expected:
                    request_id = params.get("requestId")
                    if isinstance(request_id, (str, int)) and not isinstance(request_id, bool):
                        session.approvals.pop(request_id, None)
                if session.provider == "codex" and method == "turn/started":
                    turn = params.get("turn") if isinstance(params.get("turn"), dict) else {}
                    if params.get("threadId") == session.session_id and session.busy:
                        incoming_id = turn.get("id")
                        if (not isinstance(incoming_id, str) or not incoming_id
                                or (session.turn_id is not None and session.turn_id != incoming_id)):
                            session.status = "error"
                            session.busy = False
                            session.cancel_pending = False
                            SessionManager._clear_requests(session)
                            SessionManager._emit(session, {"type": "error", "message": "Codex reported invalid or conflicting turn IDs; outcome is unknown"})
                            threading.Thread(target=session.adapter.close, daemon=True, name=f"{session.name}-turn-id-close").start()
                            return
                        session.turn_id = incoming_id
                        early = session.early_completion
                        session.early_completion = None
                        if early and early.get("id") == incoming_id:
                            SessionManager._finish_codex_turn(session, early)
                if session.provider == "codex" and method == "turn/completed":
                    turn = params.get("turn") if isinstance(params.get("turn"), dict) else {}
                    # A notification for another thread must not complete this session.
                    thread_id = params.get("threadId")
                    if (session.session_id and thread_id == session.session_id and session.busy
                            and isinstance(turn.get("id"), str) and turn["id"]):
                        if session.turn_id == turn["id"]:
                            SessionManager._finish_codex_turn(session, turn)
                        elif session.turn_id is None:
                            # The completion can precede both the response and
                            # turn/started. Retain one bounded candidate until
                            # the actual turn ID is known.
                            if session.early_completion is not None and session.early_completion != turn:
                                raise TransportError("Codex reported conflicting early completions")
                            session.early_completion = turn
                if "id" in message:
                    if session.provider == "kiro" and method == "session/request_permission":
                        session.approvals[message["id"]] = message
                    elif session.provider == "codex" and method in {"item/commandExecution/requestApproval", "item/fileChange/requestApproval", "item/tool/requestUserInput"}:
                        if expected and params.get("threadId") == expected:
                            session.approvals[message["id"]] = message
                        else:
                            session.adapter.transport.reply(message["id"], error={"code": -32602, "message": "Unknown thread"})
                            continue
                    elif session.provider == "codex":
                        session.adapter.transport.reply(message["id"], error={"code": -32601, "message": "Client method not supported"})
                        SessionManager._emit(session, {"type": "unsupported_request", "method": method})
                        continue
                SessionManager._emit(session, {"type": "provider_event", "message": message, "replay": session.status == "starting"})

    def respond_permission(self, name: str, request_id: int | str, choice: str | None, *, expected_request: dict | None = None) -> None:
        session = self.sessions[name]
        with session.lock:
            request = session.approvals.get(request_id)
            if (request is None or (expected_request is not None and request is not expected_request)
                    or session.closed.is_set() or session.status in {"error", "disconnected"}):
                raise ValueError("Unknown or already answered approval")
            if request.get("method") == "item/tool/requestUserInput":
                raise ValueError("This request needs answers, not an approval decision")
            try:
                if session.provider in {"kiro", "claude"}:
                    session.adapter.respond_permission(request_id, choice)
                else:
                    if choice not in {"accept", "decline", "cancel"}:
                        raise ValueError("Choose accept, decline, or cancel")
                    offered = request.get("params", {}).get("availableDecisions")
                    if isinstance(offered, list) and choice not in offered:
                        raise ValueError("Choice was not offered by Codex")
                    session.adapter.respond(request_id, choice)
            except TransportError as error:
                self._stop_after_uncertain_reply(session, "Permission response delivery is uncertain; session stopped")
                raise TransportError("Permission response delivery is uncertain; session stopped") from error
            del session.approvals[request_id]

    def fail_session(self, session: Session, reason: str) -> bool:
        """Stop exactly this live session after an uncertain terminal operation."""
        with self._lock:
            if self.sessions.get(session.name) is not session:
                return False
            with session.lock:
                if session.closed.is_set() or session.status in {"error", "disconnected", "closed"}:
                    return False
                session.status = "error"
                session.busy = False
                session.cancel_pending = False
                self._clear_requests(session)
                self._emit(session, {"type": "error", "message": reason})
        threading.Thread(target=session.adapter.close, daemon=True, name=f"{session.name}-terminal-failed-close").start()
        return True

    def respond_input(self, name: str, request_id: int | str, answers: dict[str, str], *, expected_request: dict | None = None) -> None:
        session = self.sessions[name]
        with session.lock:
            request = session.approvals.get(request_id)
            if (session.closed.is_set() or session.status in {"error", "disconnected"}
                    or session.provider != "codex" or request is None
                    or (expected_request is not None and request is not expected_request)
                    or request.get("method") != "item/tool/requestUserInput"):
                raise ValueError("Unknown or already answered input request")
            try:
                session.adapter.respond_input(request_id, answers)
            except TransportError as error:
                self._stop_after_uncertain_reply(session, "Input response delivery is uncertain; session stopped")
                raise TransportError("Input response delivery is uncertain; session stopped") from error
            del session.approvals[request_id]

    @staticmethod
    def _stop_after_uncertain_reply(session: Session, message: str) -> None:
        session.status = "error"
        session.busy = False
        session.cancel_pending = False
        SessionManager._clear_requests(session)
        SessionManager._emit(session, {"type": "error", "message": message})
        threading.Thread(target=session.adapter.close, daemon=True, name=f"{session.name}-reply-close").start()

    def cancel(self, name: str) -> None:
        session = self.sessions[name]
        with session.lock:
            if not session.busy:
                raise RuntimeError("Session has no active turn")
            if session.cancel_pending:
                raise RuntimeError("Cancellation is already pending")
            provider, turn_id = session.provider, session.turn_id
            if provider == "api":
                raise RuntimeError("This API does not support remote cancellation; closing the session does not confirm cancellation or prevent billing")
            if provider == "codex" and not turn_id:
                raise RuntimeError("Waiting for Codex to identify the active turn")
            session.cancel_pending = True
            session.cancel_in_flight = True
            generation = session.generation
        try:
            threading.Thread(target=self._cancel, args=(session, provider, turn_id, generation), daemon=True,
                             name=f"{name}-cancel").start()
        except RuntimeError:
            with session.lock:
                if session.generation == generation:
                    session.cancel_pending = False
                    session.cancel_in_flight = False
            raise

    @staticmethod
    def _cancel(session: Session, provider: str, turn_id: str | None, generation: int) -> None:
        try:
            with session.lock:
                if session.closed.is_set() or session.generation != generation or not session.busy:
                    return
            if provider in {"kiro", "claude"}:
                if session.adapter.cancel() is False:
                    return
            else:
                session.adapter.interrupt(turn_id)
            # Acknowledgement is not a completed turn; wait for the actual
            # provider completion notification before changing busy state.
            with session.lock:
                if session.closed.is_set() or session.generation != generation or not session.busy:
                    return
                SessionManager._emit(session, {"type": "cancel_requested"})
        except Exception as error:
            with session.lock:
                if session.closed.is_set() or session.generation != generation or not session.busy:
                    return
                session.cancel_pending = False
            SessionManager._emit(session, {"type": "cancel_error", "message": str(error)})
        finally:
            with session.lock:
                session.cancel_in_flight = False

    def set_model(self, name: str, model: str) -> bool:
        session = self.sessions[name]
        with session.lock:
            if session.cancel_in_flight:
                raise RuntimeError("Wait for the previous cancellation request to finish")
            if session.closed.is_set() or session.status != "ready" or session.busy:
                raise RuntimeError("Wait until the selected session is ready")
            if session.provider in {"codex", "api"}:
                session.adapter.set_model(model)
                return False
            session.status = "configuring"
        threading.Thread(target=self._set_provider_model, args=(session, model), daemon=True, name=f"{name}-model").start()
        return True

    @staticmethod
    def _set_provider_model(session: Session, model: str) -> None:
        try:
            session.adapter.set_model(model)
            if not SessionManager._wait_for_prior_events(session):
                return
            with session.lock:
                if session.closed.is_set() or session.status != "configuring":
                    return
                check = getattr(session.adapter, "assert_model", None)
                if check is not None:
                    check(model)
                session.status = "ready"
                SessionManager._emit(session, {"type": "model_changed", "model": model, "provider": session.provider})
        except Exception as error:
            with session.lock:
                if session.closed.is_set() or session.status != "configuring":
                    return
                # Local validation fails before any request. Other failures can
                # leave the provider's selected model unknown.
                session.status = "ready" if isinstance(error, ValueError) else "error"
                SessionManager._emit(session, {"type": "model_error", "message": str(error)})
                failed = session.status == "error"
            if failed:
                threading.Thread(target=session.adapter.close, daemon=True, name=f"{session.name}-model-failed-close").start()

    def list_models(self, name: str) -> None:
        session = self.sessions[name]
        with session.lock:
            if session.cancel_in_flight:
                raise RuntimeError("Wait for the previous cancellation request to finish")
            if session.closed.is_set() or session.status != "ready" or session.busy:
                raise RuntimeError("Wait until the selected session is ready")
        threading.Thread(target=self._list_models, args=(session,), daemon=True, name=f"{name}-models").start()

    @staticmethod
    def _list_models(session: Session) -> None:
        try:
            result = session.adapter.list_models()
            if not session.closed.is_set():
                SessionManager._emit(session, {"type": "models", "result": result})
        except Exception as error:
            if not session.closed.is_set():
                SessionManager._emit(session, {"type": "models_error", "message": str(error)})

    def close_session(self, name: str) -> None:
        """Close one explicit session; saved provider history is untouched."""
        with self._lock:
            session = self.sessions.pop(name)
        self._close_owned_session(session)

    @staticmethod
    def _close_owned_session(session: Session) -> None:
        """Attempt every owned cleanup, reporting the first failure afterward."""
        first_error = None
        with session.lock:
            session.closed.set()
            session.status = "closed"
            session.busy = False
            try:
                SessionManager._clear_requests(session)
            except Exception as error:
                first_error = error
        for resource in (session.terminal_coordinator, session.adapter):
            if resource is not None:
                try:
                    resource.close()
                except Exception as error:
                    if first_error is None:
                        first_error = error
        if first_error is not None:
            raise first_error

    def close(self) -> None:
        with self._lock:
            self._closed = True
            names = list(self.sessions)
        first_error = None
        for name in names:
            try:
                self.close_session(name)
            except Exception as error:
                # One failing provider must not leave unrelated sessions alive.
                # Preserve the first failure for the caller after all cleanup
                # attempts; do not retry a close with an uncertain outcome.
                if first_error is None:
                    first_error = error
        if first_error is not None:
            raise first_error
