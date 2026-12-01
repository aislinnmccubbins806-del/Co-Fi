"""Claude stream session adapter for the terminal hub preview."""
from __future__ import annotations

import queue
import threading
import uuid
from pathlib import Path
from typing import Any

from .claude_permissions import ClaudePermissionGate
from .claude_protocol import classify_result, validate_session_init
from .claude_transport import claude_process
from .transport import TransportError


class ClaudeSession:
    """Own one process and one explicitly selected conversation.

    A caller must drain ``next_event`` concurrently with a prompt and display
    any permission request before allowing an explicit response. The session
    UUID is provisional until a provider ``system/init`` event confirms it.
    """

    def __init__(self, executable: str, workspace: Path, *, resume_id: str | None = None, model: str | None = None,
                 env_overrides: dict[str, str] | None = None, transport: str = "environment",
                 rust_service: Path | None = None) -> None:
        self.workspace = workspace.resolve(strict=True)
        if not self.workspace.is_dir():
            raise ValueError("Workspace must be a directory")
        if model is not None and (not isinstance(model, str) or not model.strip() or model != model.strip()
                                  or len(model) > 256 or not model.isprintable() or model.startswith("-")):
            raise ValueError("Model ID must be 1-256 printable characters and must not start with a hyphen")
        session_id = resume_id or str(uuid.uuid4())
        try:
            if not isinstance(session_id, str) or str(uuid.UUID(session_id)) != session_id:
                raise ValueError
        except (ValueError, AttributeError) as error:
            raise ValueError("Claude session ID must be a canonical UUID") from error
        self.session_id = session_id
        self.resume_id = resume_id
        self.session_confirmed = False
        self._startup_models: list[dict[str, str]] | None = None
        argv = [executable, "--print", "--input-format", "stream-json", "--output-format", "stream-json",
                "--verbose", "--include-partial-messages", "--permission-prompts", "host",
                "--permission-prompt-tool", "stdio", "--permission-mode", "manual"]
        if model is not None:
            argv.extend(["--model", model])
        argv.extend(["--resume", session_id] if resume_id else ["--session-id", session_id])
        self.transport = claude_process(argv, self.workspace, env_overrides=env_overrides,
                                        transport=transport, rust_service=rust_service)
        self.permissions = ClaudePermissionGate(self.transport)
        self._state_lock = threading.Lock()
        self._turn_phase = threading.Condition(self._state_lock)
        self._phase = "idle"
        self._turn_epoch = 0
        self._turn_active = False
        self._active_message_id: str | None = None
        self._result_seen = False
        self._interrupt_requested = False
        self._uncertain_turn = False
        self._closed = False
        self._results: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=1)
        self._current_stream_id: str | None = None
        self._streamed_ids: set[str] = set()
        self._anonymous_partial = False

    def start(self) -> str:
        self.transport.start()
        try:
            envelope = self.transport.control_response({"subtype": "initialize"})
            payload = envelope.get("response")
            if not isinstance(payload, dict):
                raise TransportError("Claude returned an invalid initialization response")
            if payload.get("current_permission_mode") != "default":
                raise TransportError("Claude did not confirm standard permission mode")
            state = payload.get("session_state")
            if state not in (None, "idle") or (self.resume_id and state != "idle"):
                raise TransportError("Claude session is not idle; inspect it before reconnecting")
            for field in ("pending_permission_requests", "pending_user_dialog_requests"):
                pending = envelope.get(field)
                if self.resume_id and pending is None:
                    raise TransportError("Claude did not report pending requests; resume is unsafe")
                if pending is not None and (not isinstance(pending, list) or pending):
                    raise TransportError("Claude has pending requests that cannot yet be restored")
            models = payload.get("models")
            if isinstance(models, list) and len(models) <= 500:
                entries = []
                for entry in models:
                    if not isinstance(entry, dict):
                        break
                    model_id, name = entry.get("value"), entry.get("displayName")
                    if (not isinstance(model_id, str) or not model_id or len(model_id) > 256 or not model_id.isprintable()
                            or not isinstance(name, str) or not name or len(name) > 256 or not name.isprintable()):
                        break
                    entries.append({"id": model_id, "name": name})
                else:
                    self._startup_models = entries
            if self.resume_id:
                # Export is read-only and happens only after an explicit
                # resume. Some CLI versions do not support this control;
                # failure must not invent history or send a user prompt.
                try:
                    history = self.transport.control({"subtype": "export_conversation"}, timeout=5.0)
                    text = history.get("text") if isinstance(history, dict) else None
                    if not isinstance(text, str):
                        raise TransportError("Claude returned invalid history")
                    event = {"type": "cofai_resume_history", "text": text[-100_000:],
                             "truncated": len(text) > 100_000}
                except TransportError:
                    event = {"type": "cofai_resume_history_unavailable"}
                try:
                    self.transport.events.put_nowait(event)
                except queue.Full as error:
                    raise TransportError("Claude history event buffer is full") from error
            return self.session_id
        except BaseException:
            self.transport.close()
            raise

    def prepare_prompt(self) -> None:
        """Reserve a turn before the manager starts its prompt worker."""
        with self._turn_phase:
            if self._closed or self._phase != "idle" or self._uncertain_turn:
                raise TransportError("Claude session is not ready for another prompt")
            self._turn_epoch += 1
            self._phase = "pending"

    def abort_prepared_prompt(self) -> None:
        with self._turn_phase:
            if self._phase == "pending":
                self._phase = "idle"
                self._turn_phase.notify_all()

    def prompt(self, text: str, *, timeout: float = 3600.0) -> dict[str, Any]:
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Message cannot be empty")
        with self._turn_phase:
            if self._closed or self._turn_active:
                raise TransportError("Claude session is closed or already has an active turn")
            if self._uncertain_turn:
                raise TransportError("Previous prompt outcome is unknown; reconnect before sending another")
            if self._phase == "idle":
                self._turn_epoch += 1
                self._phase = "pending"
            if self._phase != "pending":
                raise TransportError("Claude session is not ready for another prompt")
            epoch = self._turn_epoch
            self._turn_active = True
            self._active_message_id = str(uuid.uuid4())
            self._result_seen = False
            self._interrupt_requested = False
            self._current_stream_id = None
            self._streamed_ids.clear()
            self._anonymous_partial = False
        try:
            try:
                self.transport.send_user(text, self.session_id, message_id=self._active_message_id)
                with self._turn_phase:
                    if self._turn_epoch == epoch and self._phase == "pending":
                        self._phase = "sent"
                        self._turn_phase.notify_all()
                result = self._results.get(timeout=timeout)
            except (queue.Empty, TransportError) as error:
                with self._state_lock:
                    self._uncertain_turn = True
                raise TransportError("Claude prompt outcome is unknown; inspect the session before retrying") from error
            if "failure" in result:
                with self._state_lock:
                    self._uncertain_turn = True
                raise TransportError(str(result["failure"]))
            return result
        finally:
            with self._turn_phase:
                self._turn_active = False
                self._active_message_id = None
                if self._turn_epoch == epoch and self._phase not in {"cancelling", "closed"}:
                    self._phase = "idle"
                self._turn_phase.notify_all()

    def next_event(self, timeout: float | None = None) -> dict[str, Any]:
        try:
            event = self.transport.events.get(timeout=timeout)
            if event.get("method") == "cofai/transport_closed":
                self._signal_failure("Claude connection closed; prompt outcome may be unknown")
                return event
            if event.get("type") == "system" and event.get("subtype") == "init":
                validate_session_init(event, self.session_id)
                self.session_confirmed = True
            elif "session_id" in event and event["session_id"] != self.session_id:
                raise TransportError("Claude sent an event for a different session")
            if event.get("type") == "control_request":
                if not self.session_confirmed:
                    raise TransportError("Claude requested permission before confirming the session")
                try:
                    self.permissions.observe(event)
                except ValueError as error:
                    raise TransportError(str(error)) from error
            elif event.get("type") == "control_cancel_request":
                request_id = event.get("request_id")
                if not isinstance(request_id, str) or not request_id:
                    raise TransportError("Claude sent an invalid permission cancellation ID")
                event = {**event, "_cofai_active_cancellation": self.permissions.cancel(request_id)}
            elif event.get("type") == "result":
                with self._state_lock:
                    active = self._turn_active
                    if active:
                        if self._result_seen:
                            raise TransportError("Claude sent multiple results for one turn")
                        if event.get("user_message_uuid") != self._active_message_id:
                            raise TransportError("Claude result did not identify the active user message")
                        if not self.session_confirmed:
                            raise TransportError("Claude result arrived before session confirmation")
                        outcome = classify_result(event, self.session_id, interrupt_requested=self._interrupt_requested)
                        self._result_seen = True
                if active:
                    try:
                        self._results.put_nowait({"outcome": outcome, "result": event})
                    except queue.Full as error:
                        raise TransportError("Claude sent multiple turn results") from error
            return event
        except queue.Empty:
            raise
        except Exception as error:
            self._signal_failure(str(error))
            raise

    def _signal_failure(self, message: str) -> None:
        with self._state_lock:
            active = self._turn_active
        if active:
            try:
                self._results.put_nowait({"failure": message})
            except queue.Full:
                pass

    def respond_permission(self, request_id: str, choice: str) -> None:
        self.permissions.respond(request_id, choice)

    def list_models(self) -> dict[str, Any]:
        """Return the provider's startup snapshot, not a live availability check."""
        if self._startup_models is None:
            raise ValueError("Claude did not provide a usable startup model list")
        return {"models": [dict(model) for model in self._startup_models], "source": "startup", "has_more": False}

    def set_model(self, model: str) -> None:
        """Request a model change; the provider acknowledges or rejects it."""
        if (not isinstance(model, str) or not model.strip() or model != model.strip()
                or len(model) > 256 or not model.isprintable() or model.startswith("-")):
            raise ValueError("Model ID must be 1-256 printable characters and must not start with a hyphen")
        self.transport.control({"subtype": "set_model", "model": model})

    def clear_pending_requests(self) -> None:
        self.permissions.clear()

    def translate_event(self, event: dict[str, Any]) -> list[dict[str, Any]]:
        """Map supported provider events to the hub's existing display format."""
        kind = event.get("type")
        if kind == "control_request":
            return [{"id": event["request_id"], "method": "cofai/claude_permission", "params": event["request"]}]
        if kind == "control_cancel_request":
            if event.get("_cofai_active_cancellation") is True:
                return [{"method": "cofai/claude_permission_cancelled", "params": {"requestId": event.get("request_id")}}]
            return []
        if kind == "system" and event.get("subtype") == "init":
            return [{"method": "cofai/claude_confirmed", "params": {}}]
        if kind == "cofai_resume_history":
            return [{"method": "cofai/claude_history", "params": {"text": event.get("text"), "truncated": event.get("truncated")}}]
        if kind == "cofai_resume_history_unavailable":
            return [{"method": "cofai/claude_history_unavailable", "params": {}}]
        if event.get("parent_tool_use_id") is not None or event.get("historical") is True:
            return []
        text = None
        if kind == "stream_event":
            raw = event.get("event")
            if not isinstance(raw, dict):
                return []
            if raw.get("type") == "message_start":
                message = raw.get("message")
                self._current_stream_id = message.get("id") if isinstance(message, dict) and isinstance(message.get("id"), str) else None
                self._anonymous_partial = False
            elif raw.get("type") == "content_block_delta":
                delta = raw.get("delta")
                if isinstance(delta, dict) and delta.get("type") == "text_delta" and isinstance(delta.get("text"), str):
                    text = delta["text"]
                    if self._current_stream_id:
                        self._streamed_ids.add(self._current_stream_id)
                        if len(self._streamed_ids) > 500:
                            raise TransportError("Claude sent too many streamed messages")
                    else:
                        self._anonymous_partial = True
        elif kind == "assistant":
            message = event.get("message")
            if isinstance(message, dict):
                message_id = message.get("id")
                if (isinstance(message_id, str) and message_id in self._streamed_ids) or self._anonymous_partial:
                    self._anonymous_partial = False
                    return []
                content = message.get("content")
                if isinstance(content, list):
                    text = "".join(item["text"] for item in content if isinstance(item, dict)
                                   and item.get("type") == "text" and isinstance(item.get("text"), str))
        if text:
            return [{"method": "item/agentMessage/delta", "params": {"threadId": self.session_id, "delta": text}}]
        return []

    def cancel(self) -> bool:
        with self._turn_phase:
            epoch = self._turn_epoch
            while self._phase == "pending" and self._turn_epoch == epoch:
                self._turn_phase.wait()
            if (self._turn_epoch != epoch or self._phase != "sent"
                    or not self._turn_active or self._result_seen):
                return False
            self._interrupt_requested = True
            self._phase = "cancelling"
        try:
            self.transport.control({"subtype": "interrupt"})
            return True
        finally:
            with self._turn_phase:
                if self._turn_epoch == epoch and self._phase == "cancelling":
                    self._phase = "sent" if self._turn_active else "idle"
                self._turn_phase.notify_all()

    def close(self) -> None:
        with self._turn_phase:
            self._closed = True
            self._phase = "closed"
            self._turn_phase.notify_all()
        self._signal_failure("Claude session closed; prompt outcome may be unknown")
        self.transport.close()
