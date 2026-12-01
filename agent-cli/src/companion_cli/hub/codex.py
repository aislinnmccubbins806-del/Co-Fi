"""Codex app-server adapter. A session owns exactly one provider process."""
from __future__ import annotations

from pathlib import Path
import hashlib
import threading
from typing import Any

from .transport import provider_process, TransportError


def approval_choices(params: dict[str, Any]) -> list[str]:
    """Return supported choices, restricted by any provider-supplied list."""
    choices = ["accept", "decline", "cancel"]
    offered = params.get("availableDecisions")
    return [choice for choice in choices if choice in offered] if isinstance(offered, list) else choices


class CodexSession:
    def __init__(self, executable: str, workspace: Path, *, resume_id: str | None = None, model: str | None = None,
                 env_overrides: dict[str, str] | None = None, transport: str = "environment",
                 rust_service: Path | None = None) -> None:
        self.workspace = workspace.resolve(strict=True)
        if not self.workspace.is_dir():
            raise ValueError("Workspace must be a directory")
        self.transport = provider_process([executable, "app-server", "--listen", "stdio://"], self.workspace, jsonrpc=False,
                                          env_overrides=env_overrides, transport=transport, rust_service=rust_service)
        self.thread_id: str | None = None
        self.resume_id = resume_id
        self.model = model
        self._permissions: dict[int | str, set[str]] = {}
        self._questions: dict[int | str, set[str]] = {}
        # Retired requests can still have a delayed resolution notification.
        # Hash IDs to bound retained memory even for very long provider IDs.
        self._unresolved_retired: dict[bytes, int] = {}
        self._retired_overflow = False
        self._lock = threading.Lock()
        self._uncertain_turn = False

    @staticmethod
    def _request_key(request_id: int | str) -> bytes:
        prefix = b's' if isinstance(request_id, str) else b'i'
        return hashlib.sha256(prefix + str(request_id).encode('utf-8', errors='surrogatepass')).digest()

    def _retire(self, request_id: int | str) -> None:
        """Record a request whose later provider resolution is unconfirmed; lock held."""
        if self._retired_overflow:
            return
        key = self._request_key(request_id)
        if ((key not in self._unresolved_retired and len(self._unresolved_retired) >= 16_384)
                or self._unresolved_retired.get(key, 0) >= 0xffffffff):
            self._unresolved_retired.clear()
            self._retired_overflow = True
            return
        self._unresolved_retired[key] = self._unresolved_retired.get(key, 0) + 1

    def start(self, resume_id: str | None = None) -> str:
        resume_id = resume_id or self.resume_id
        self.transport.start()
        try:
            self.transport.request("initialize", {"clientInfo": {"name": "cof-ai", "version": "0.1.0"}})
            self.transport.notify("initialized", {})
            if resume_id:
                # Scope requests that arrive during resume to the explicitly
                # selected thread, before the resume response is returned.
                self.thread_id = resume_id
                params = {"threadId": resume_id, "cwd": str(self.workspace)}
                if self.model:
                    params["model"] = self.model
                result = self.transport.request("thread/resume", params)
            else:
                params = {"cwd": str(self.workspace)}
                if self.model:
                    params["model"] = self.model
                result = self.transport.request("thread/start", params)
            thread = result.get("thread") if isinstance(result, dict) else None
            thread_id = thread.get("id") if isinstance(thread, dict) else None
            if not isinstance(thread_id, str) or not thread_id:
                raise TransportError("Codex did not return a thread ID")
            if resume_id and thread_id != resume_id:
                raise TransportError("Codex returned a different thread than the one selected")
            self.thread_id = thread_id
            if resume_id:
                # History is provider-owned and only returned after an explicit
                # resume. Keep it separate from live deltas and from sharing.
                history = []
                turns = thread.get("turns", [])
                if isinstance(turns, list):
                    for turn in turns[-50:]:
                        if not isinstance(turn, dict) or not isinstance(turn.get("items"), list):
                            continue
                        for item in turn["items"]:
                            if not isinstance(item, dict):
                                continue
                            if item.get("type") == "agentMessage" and isinstance(item.get("text"), str):
                                history.append({"role": "agent", "text": item["text"][:10000]})
                            elif item.get("type") == "userMessage" and isinstance(item.get("content"), list):
                                parts = [part["text"] for part in item["content"] if isinstance(part, dict)
                                         and part.get("type") == "text" and isinstance(part.get("text"), str)]
                                if parts:
                                    history.append({"role": "user", "text": "\n".join(parts)[:10000]})
                self.transport.events.put_nowait({"method": "cofai/resumed_history", "params": {"messages": history[-100:]}})
            return thread_id
        except Exception:
            self.thread_id = None
            self.transport.close()
            raise

    def supports_image_input(self) -> bool:
        """The app-server input protocol supports images; model access is separate."""
        return True

    def prompt(self, text: str) -> Any:
        if not self.thread_id:
            raise TransportError("Codex session is not ready")
        if not text.strip():
            raise ValueError("Prompt cannot be empty")
        if self._uncertain_turn:
            raise TransportError("Previous prompt outcome is unknown; reconnect before sending another")
        inputs = [{"type": "text", "text": str(text)}]
        if hasattr(text, 'image'):
            # Send the Rust-packaged snapshot, not a path the provider rereads later.
            for image in getattr(text, 'images', (text.image,)):
                inputs.append({'type': 'image', 'url': f"data:{image['mimeType']};base64,{image['data']}"})
        params: dict[str, Any] = {"threadId": self.thread_id, "input": inputs}
        if self.model:
            params["model"] = self.model
        try:
            return self.transport.request("turn/start", params)
        except TransportError:
            self._uncertain_turn = True
            raise

    def set_model(self, model: str) -> None:
        """Select a model for the next turn; the provider validates it then."""
        if not isinstance(model, str) or not model.strip() or model != model.strip() or len(model) > 256 or not model.isprintable():
            raise ValueError("Model ID must be 1-256 printable characters")
        self.model = model

    def list_models(self) -> dict[str, Any]:
        """Fetch up to five provider model pages without inventing results."""
        if not self.thread_id:
            raise TransportError("Codex session is not ready")
        models = []
        cursor = None
        seen: set[str] = set()
        for _ in range(5):
            params: dict[str, Any] = {"limit": 100, "includeHidden": False}
            if cursor is not None:
                params["cursor"] = cursor
            result = self.transport.request("model/list", params)
            if not isinstance(result, dict) or not isinstance(result.get("data"), list) or len(result["data"]) > 100:
                raise TransportError("Codex returned an invalid model list")
            for entry in result["data"]:
                if not isinstance(entry, dict) or not isinstance(entry.get("model"), str):
                    raise TransportError("Codex returned an invalid model entry")
                models.append({"id": entry["model"], "name": entry.get("displayName", entry["model"])})
            cursor = result.get("nextCursor")
            if cursor is None:
                return {"models": models, "has_more": False}
            if not isinstance(cursor, str) or not cursor or cursor in seen:
                raise TransportError("Codex returned an invalid or repeated model cursor")
            seen.add(cursor)
        return {"models": models, "has_more": True}

    def interrupt(self, turn_id: str) -> Any:
        if not self.thread_id:
            raise TransportError("Codex session is not ready")
        return self.transport.request("turn/interrupt", {"threadId": self.thread_id, "turnId": turn_id})

    def next_event(self, timeout: float | None = None) -> dict[str, Any]:
        event = self.transport.events.get(timeout=timeout)
        if "id" not in event:
            params = event.get("params")
            if isinstance(params, dict) and params.get("threadId") == self.thread_id:
                with self._lock:
                    if event.get("method") == "serverRequest/resolved":
                        request_id = params.get("requestId")
                        if isinstance(request_id, (str, int)) and not isinstance(request_id, bool):
                            key = self._request_key(request_id)
                            retired = self._unresolved_retired.get(key, 0)
                            active = request_id in self._permissions or request_id in self._questions
                            if self._retired_overflow:
                                if active:
                                    raise TransportError("Codex request resolution is ambiguous after tracking capacity was reached")
                                return {"method": "cofai/retired_request_resolved", "params": {}}
                            if retired and active:
                                raise TransportError("Codex sent an ambiguous resolution for a reused request ID")
                            if retired:
                                if retired == 1:
                                    del self._unresolved_retired[key]
                                else:
                                    self._unresolved_retired[key] = retired - 1
                                # Do not forward a retired resolution as a new
                                # actionable-session request event.
                                return {"method": "cofai/retired_request_resolved", "params": {}}
                            self._permissions.pop(request_id, None)
                            self._questions.pop(request_id, None)
            return event
        request_id = event["id"]
        method = event.get("method")
        params = event.get("params")
        if isinstance(request_id, (str, int)) and not isinstance(request_id, bool):
            with self._lock:
                if request_id in self._questions or request_id in self._permissions:
                    raise TransportError("Codex reused an outstanding request ID")
        supported = {"item/commandExecution/requestApproval", "item/fileChange/requestApproval"}
        if (isinstance(request_id, (str, int)) and not isinstance(request_id, bool)
                and method == "item/tool/requestUserInput" and isinstance(params, dict)
                and params.get("threadId") == self.thread_id):
            questions = params.get("questions")
            if (isinstance(questions, list) and 0 < len(questions) <= 10
                    and all(isinstance(q, dict) and isinstance(q.get("id"), str)
                            and q["id"] and not q.get("isSecret", False) for q in questions)):
                ids = {q["id"] for q in questions}
                if len(ids) == len(questions):
                    with self._lock:
                        if request_id in self._questions or request_id in self._permissions:
                            raise TransportError("Codex reused an outstanding request ID")
                        self._questions[request_id] = ids
                    return event
        if (isinstance(request_id, (str, int)) and not isinstance(request_id, bool)
                and method in supported and isinstance(params, dict)
                and params.get("threadId") == self.thread_id):
            decisions = set(approval_choices(params))
            if decisions:
                with self._lock:
                    if request_id in self._questions or request_id in self._permissions:
                        raise TransportError("Codex reused an outstanding request ID")
                    self._permissions[request_id] = decisions
                return event
        self.transport.reply(request_id, error={"code": -32601, "message": "Client method not supported"})
        if isinstance(request_id, (str, int)) and not isinstance(request_id, bool):
            with self._lock:
                self._retire(request_id)
        return {"method": "cofai/unsupported_request", "params": {"method": method}}

    def respond(self, request_id: int | str, decision: str) -> None:
        with self._lock:
            allowed = self._permissions.get(request_id)
            if allowed is None or decision not in allowed:
                raise ValueError("Decision was not offered for an outstanding approval")
            self.transport.reply(request_id, result={"decision": decision})
            self._retire(request_id)
            del self._permissions[request_id]

    def respond_input(self, request_id: int | str, answers: dict[str, str]) -> None:
        with self._lock:
            required = self._questions.get(request_id)
            if (required is None or set(answers) != required
                    or any(not isinstance(answer, str) or not answer.strip() or len(answer) > 4000 for answer in answers.values())):
                raise ValueError("Answer every question in the outstanding request")
            self.transport.reply(request_id, result={"answers": {key: {"answers": [value]} for key, value in answers.items()}})
            self._retire(request_id)
            del self._questions[request_id]

    def clear_pending_requests(self) -> None:
        """Forget unanswered requests once their turn is no longer active."""
        with self._lock:
            for request_id in (*self._permissions, *self._questions):
                self._retire(request_id)
            self._permissions.clear()
            self._questions.clear()

    def close(self) -> None:
        self.transport.close()
