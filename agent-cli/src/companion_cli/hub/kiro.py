"""ACP v1 session adapter used by Kiro and compatible providers.

The consumer must drain events while a prompt is running so provider permission
requests can be displayed and answered. No tool or workspace trust is granted
by this adapter, and context is never sent without an explicit prompt.
"""
from __future__ import annotations

import hashlib
import copy
import json
import re
import threading
from pathlib import Path
from typing import Any

from .transport import provider_process, TransportError

_TERMINAL_CANCELLED = object()


class KiroSession:
    """Own one local ACP process and one independently scoped conversation."""

    def __init__(self, executable: str, workspace: Path, *, agent: str | None = None,
                 model: str | None = None, resume_id: str | None = None,
                 launch_args: tuple[str, ...] | None = None, env_overrides: dict[str, str] | None = None,
                 terminal_capability: bool = False, terminal_input: bool = False, transport: str = "environment",
                 rust_service: Path | None = None, mcp_servers: list[dict[str, Any]] | None = None) -> None:
        if type(terminal_capability) is not bool or type(terminal_input) is not bool or (terminal_input and not terminal_capability):
            raise ValueError("Invalid terminal capability")
        self.workspace = workspace.resolve(strict=True)
        if not self.workspace.is_dir():
            raise ValueError("Workspace must be a directory")
        self._mcp_servers = self._validate_mcp_servers(mcp_servers)
        for label, value in (("agent", agent), ("model", model), ("resume ID", resume_id)):
            if value is not None and (not isinstance(value, str) or not value.strip()
                                      or value != value.strip() or len(value) > 256
                                      or not value.isprintable() or (label != "resume ID" and value.startswith("-"))):
                raise ValueError(f"Invalid {label}")
        argv = [executable, *(launch_args if launch_args is not None else ("acp",))]
        if agent:
            argv.extend(["--agent", agent])
        if model:
            argv.extend(["--model", model])
        self.transport = provider_process(argv, self.workspace, env_overrides=env_overrides,
                                          transport=transport, rust_service=rust_service)
        self.resume_id = resume_id
        self.session_id: str | None = None
        self.capabilities: dict[str, Any] = {}
        self._startup_models: dict[str, Any] | None = None
        self._model_config_id: str | None = None
        self._model_lock = threading.Lock()
        self._model_generation = 0
        self._turn_lock = threading.Lock()
        self._turn_phase = threading.Condition()
        self._phase = "idle"
        self._turn_epoch = 0
        self._permission_lock = threading.Lock()
        self._permissions: dict[int | str, tuple[set[str], dict[str, Any]]] = {}
        self._retired_requests: dict[bytes, int] = {}
        self._retired_overflow = False
        self._terminal_capability = terminal_capability
        self._terminal_input = terminal_input
        self._terminal_requests: dict[int | str, dict[str, Any]] = {}
        self._uncertain_turn = False

    @staticmethod
    def _validate_mcp_servers(servers):
        """Accept only bounded, explicitly supplied ACP stdio MCP configuration.

        Credentials remain in the private session configuration; callers must
        not persist this value or copy it into a model prompt or transcript.
        """
        if servers is None:
            return []
        if not isinstance(servers, list) or len(servers) > 16:
            raise ValueError('Expected at most 16 ACP stdio MCP servers')
        names = set()
        for server in servers:
            if not isinstance(server, dict) or set(server) != {'name', 'command', 'args', 'env'}:
                raise ValueError('MCP server requires name, command, args and env')
            name, command, args, environment = (server[key] for key in ('name', 'command', 'args', 'env'))
            if (not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', name)
                    or name.casefold() in names):
                raise ValueError('Invalid or duplicate MCP server name')
            names.add(name.casefold())
            if (not isinstance(command, str) or not 1 <= len(command) <= 4096
                    or not command.isprintable() or not Path(command).is_absolute()
                    or Path(command).suffix.casefold() in {'.cmd', '.bat'}):
                raise ValueError('MCP command must be an absolute executable path, not a batch file')
            if (not isinstance(args, list) or len(args) > 32
                    or any(not isinstance(arg, str) or len(arg) > 4096 or '\x00' in arg for arg in args)):
                raise ValueError('Invalid or oversized MCP argument list')
            if not isinstance(environment, list) or len(environment) > 64:
                raise ValueError('Expected at most 64 MCP environment entries')
            variables = set()
            for entry in environment:
                if not isinstance(entry, dict) or set(entry) != {'name', 'value'}:
                    raise ValueError('MCP environment requires name and value')
                key, value = entry['name'], entry['value']
                if (not isinstance(key, str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,127}', key)
                        or key.casefold() in variables or not isinstance(value, str)
                        or len(value) > 8192 or '\x00' in value):
                    raise ValueError('Invalid or duplicate MCP environment entry')
                variables.add(key.casefold())
        if len(json.dumps(servers, ensure_ascii=True).encode('ascii')) > 65536:
            raise ValueError('MCP configuration exceeds the 64KiB limit')
        return copy.deepcopy(servers)

    @staticmethod
    def _request_key(request_id: int | str) -> bytes:
        prefix = b's' if isinstance(request_id, str) else b'i'
        return hashlib.sha256(prefix + str(request_id).encode('utf-8', errors='surrogatepass')).digest()

    def _retire(self, request_id: int | str) -> None:
        """Remember a request which may still receive a late cancellation; lock held."""
        if self._retired_overflow:
            return
        key = self._request_key(request_id)
        if ((key not in self._retired_requests and len(self._retired_requests) >= 16_384)
                or self._retired_requests.get(key, 0) >= 0xffffffff):
            self._retired_requests.clear()
            self._retired_overflow = True
            return
        self._retired_requests[key] = self._retired_requests.get(key, 0) + 1

    def start(self) -> None:
        """Start only after explicit user selection, then negotiate ACP v1."""
        self.transport.start()
        try:
            result = self.transport.request("initialize", {
                "protocolVersion": 1,
                "clientCapabilities": ({"terminal": True, "_meta": {"kiro": {"terminalInput": True}}}
                                       if self._terminal_input else {"terminal": True} if self._terminal_capability else {}),
                "clientInfo": {"name": "cof-ai", "version": "0.1.0"},
            })
            if not isinstance(result, dict) or result.get("protocolVersion") != 1:
                raise TransportError("Provider did not negotiate supported ACP version 1")
            capabilities = result.get("agentCapabilities", {})
            if not isinstance(capabilities, dict):
                raise TransportError("ACP provider returned invalid capabilities")
            self.capabilities = capabilities
            if self.resume_id:
                if capabilities.get("loadSession") is not True:
                    raise TransportError("ACP provider does not advertise session loading")
                # Replay and permission notifications may arrive before the
                # load response; scope them to the explicitly selected ID.
                self.session_id = self.resume_id
                loaded = self.transport.request("session/load", {
                    "sessionId": self.resume_id, "cwd": str(self.workspace), "mcpServers": copy.deepcopy(self._mcp_servers),
                })
                if not isinstance(loaded, dict):
                    raise TransportError("ACP provider returned an invalid session-load result")
                self._remember_models(loaded, only_if_unset=True)
            else:
                created = self.transport.request("session/new", {
                    "cwd": str(self.workspace), "mcpServers": copy.deepcopy(self._mcp_servers),
                })
                if not isinstance(created, dict) or not isinstance(created.get("sessionId"), str) or not created["sessionId"]:
                    raise TransportError("ACP provider did not return a valid session ID")
                self.session_id = created["sessionId"]
                self._remember_models(created, only_if_unset=True)
        except BaseException as error:
            self.session_id = None
            self.transport.close()
            if self._mcp_servers and isinstance(error, Exception):
                # A provider error may echo session/new parameters, including
                # private bridge tokens. Do not put that payload in the UI.
                raise TransportError('ACP setup with MCP servers failed; provider details withheld to protect server credentials') from None
            raise

    def _remember_models(self, result: dict[str, Any], *, only_if_unset: bool = False) -> None:
        """Retain only a valid, bounded model list supplied at startup."""
        config = self._parse_model_config(result.get("configOptions"))
        if config is not None:
            with self._model_lock:
                if only_if_unset and self._model_generation:
                    return
                self._model_config_id, self._startup_models = config
                self._model_generation += 1
            return
        models = result.get("models")
        if not isinstance(models, dict):
            return
        entries = models.get("availableModels")
        current = models.get("currentModelId")
        if (not isinstance(entries, list) or len(entries) > 500
                or (current is not None and (not isinstance(current, str) or len(current) > 256))):
            return
        if not all(isinstance(item, dict) and isinstance(item.get("modelId"), str)
                   and 0 < len(item["modelId"]) <= 256 and isinstance(item.get("name"), str)
                   and 0 < len(item["name"]) <= 256 for item in entries):
            return
        with self._model_lock:
            if only_if_unset and self._model_generation:
                return
            self._startup_models = {"models": [{"id": item["modelId"], "name": item["name"]} for item in entries],
                                    "current": current, "source": "startup", "has_more": False}

    def list_models(self) -> dict[str, Any]:
        with self._model_lock:
            if self._startup_models is None:
                raise ValueError("Provider did not supply a usable model list")
            return {**self._startup_models, "models": list(self._startup_models["models"])}

    @staticmethod
    def _parse_model_config(options: object) -> tuple[str, dict[str, Any]] | None:
        if not isinstance(options, list) or len(options) > 100:
            return None
        matches = [item for item in options if isinstance(item, dict)
                   and item.get("type") == "select" and item.get("category") == "model"]
        if len(matches) != 1:
            return None
        option = matches[0]
        config_id, current, raw = option.get("id"), option.get("currentValue"), option.get("options")
        if (not isinstance(config_id, str) or not 0 < len(config_id) <= 256
                or not isinstance(current, str) or len(current) > 256 or not isinstance(raw, list) or len(raw) > 500):
            return None
        entries = []
        for item in raw:
            if isinstance(item, dict) and "group" in item:
                grouped = item.get("options")
                if not isinstance(grouped, list) or len(grouped) > 500:
                    return None
                entries.extend(grouped)
            else:
                entries.append(item)
            if len(entries) > 500:
                return None
        if not all(isinstance(item, dict) and isinstance(item.get("value"), str)
                   and 0 < len(item["value"]) <= 256 and isinstance(item.get("name"), str)
                   and 0 < len(item["name"]) <= 256 for item in entries):
            return None
        ids = [item["value"] for item in entries]
        if len(set(ids)) != len(ids):
            return None
        return config_id, {"models": [{"id": item["value"], "name": item["name"]} for item in entries],
                           "current": current, "source": "startup", "has_more": False}

    def set_model(self, model: str) -> None:
        with self._model_lock:
            if not self.session_id or self._model_config_id is None or self._startup_models is None:
                raise ValueError("Provider did not advertise a supported model setting")
            if model not in {item["id"] for item in self._startup_models["models"]}:
                raise ValueError("Model was not offered by the provider's last confirmed model list")
            config_id, generation = self._model_config_id, self._model_generation
        result = self.transport.request("session/set_config_option", {
            "sessionId": self.session_id, "configId": config_id, "value": model,
        })
        confirmed = self._parse_model_config(result.get("configOptions")) if isinstance(result, dict) else None
        if confirmed is None or confirmed[0] != config_id or confirmed[1]["current"] != model:
            raise TransportError("Provider did not confirm the model change; outcome may be unknown")
        with self._model_lock:
            if self._model_generation != generation:
                if (self._model_config_id != config_id or self._startup_models is None
                        or self._startup_models["current"] != model):
                    raise TransportError("Provider model settings changed during confirmation; outcome may be unknown")
            else:
                self._startup_models = confirmed[1]
                self._startup_models["source"] = "confirmed"
                self._model_generation += 1

    def assert_model(self, model: str) -> None:
        with self._model_lock:
            if self._startup_models is None or self._startup_models.get("current") != model:
                raise TransportError("Provider model settings changed during confirmation; outcome may be unknown")

    def prepare_prompt(self) -> None:
        """Reserve the next prompt before its worker can race cancellation."""
        with self._turn_phase:
            if self._phase != "idle":
                raise TransportError("ACP session is not ready for another prompt")
            self._turn_epoch += 1
            self._phase = "pending"

    def abort_prepared_prompt(self) -> None:
        with self._turn_phase:
            if self._phase == "pending":
                self._phase = "idle"
                self._turn_phase.notify_all()

    def supports_image_input(self) -> bool:
        capabilities = self.capabilities.get('promptCapabilities', {})
        return isinstance(capabilities, dict) and capabilities.get('image') is True

    def prompt(self, text: str, *, timeout: float = 3600.0) -> dict[str, Any]:
        """Send one user message; completion is the ACP prompt response.

        Call on a worker thread. If it times out, delivery is ambiguous and must
        not be retried automatically.
        """
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Prompt cannot be empty")
        from .image_input import ImagePrompt
        blocks = [{"type": "text", "text": str(text)}]
        if isinstance(text, ImagePrompt):
            if not self.supports_image_input():
                raise ValueError('Provider does not advertise image input')
            for image in text.images:
                blocks.append({'type': 'image', 'mimeType': image['mimeType'], 'data': image['data']})
        if not self.session_id:
            raise TransportError("ACP session is not ready")
        if not self._turn_lock.acquire(blocking=False):
            raise TransportError("ACP session already has an active prompt")
        with self._turn_phase:
            if self._phase == "idle":
                self._turn_epoch += 1
                self._phase = "pending"
            epoch = self._turn_epoch
            if self._phase != "pending":
                self._turn_lock.release()
                raise TransportError("ACP session is not ready for another prompt")
        def sent() -> None:
            with self._turn_phase:
                if self._turn_epoch == epoch and self._phase == "pending":
                    self._phase = "sent"
                    self._turn_phase.notify_all()
        try:
            if self._uncertain_turn:
                raise TransportError("Previous prompt outcome is unknown; reconnect before sending another")
            try:
                result = self.transport.request("session/prompt", {
                    "sessionId": self.session_id, "prompt": blocks,
                }, timeout=timeout, on_sent=sent)
            except TransportError:
                # Never guess whether the provider received a lost or timed-out
                # request. Reconnect and inspect the session before continuing.
                self._uncertain_turn = True
                raise
            if not isinstance(result, dict) or not isinstance(result.get("stopReason"), str):
                self._uncertain_turn = True
                raise TransportError("ACP provider returned an invalid prompt result")
            return result
        finally:
            with self._turn_phase:
                if self._turn_epoch == epoch and self._phase != "closed":
                    self._phase = "idle"
                    self._turn_phase.notify_all()
            self._turn_lock.release()

    def cancel(self) -> bool:
        if not self.session_id:
            raise TransportError("ACP session is not ready")
        with self._turn_phase:
            while self._phase == "pending":
                self._turn_phase.wait()
            if self._phase != "sent":
                return False
            self.transport.notify("session/cancel", {"sessionId": self.session_id})
            return True

    def next_event(self, timeout: float | None = None) -> dict[str, Any]:
        """Return a provider event; reject unsupported provider requests."""
        event = self.transport.events.get(timeout=timeout)
        if "id" not in event:
            if event.get("method") == "$/cancel_request":
                params = event.get("params")
                request_id = params.get("requestId") if isinstance(params, dict) else None
                if isinstance(request_id, (int, str)) and not isinstance(request_id, bool):
                    with self._permission_lock:
                        key = self._request_key(request_id)
                        retired = self._retired_requests.get(key, 0)
                        active = request_id in self._permissions or request_id in self._terminal_requests
                        if (self._retired_overflow or retired) and active:
                            raise TransportError("ACP sent an ambiguous cancellation for a reused request ID")
                        if self._retired_overflow:
                            return {"method": "cofai/retired_request_resolved", "params": {}}
                        if retired:
                            if retired == 1:
                                del self._retired_requests[key]
                            else:
                                self._retired_requests[key] = retired - 1
                            return {"method": "cofai/retired_request_resolved", "params": {}}
                        permission = self._permissions.pop(request_id, None)
                        cancelled = self._terminal_requests.pop(request_id, None)
                        if cancelled is not None:
                            # The marker cannot arrive over JSON. Keeping it
                            # on the original object makes cancellation
                            # observable before the manager drains this event.
                            cancelled["_cofai_terminal_cancelled"] = _TERMINAL_CANCELLED
                    if permission is not None:
                        event = {**event, "_cancelled_permission_request": permission[1]}
                    if cancelled is not None:
                        # Keep the original object identity for the local
                        # coordinator; an ID may immediately be reused.
                        event = {**event, "_cancelled_terminal_request": cancelled}
            return event
        request_id = event["id"]
        if not isinstance(request_id, (int, str)) or isinstance(request_id, bool):
            raise TransportError("ACP provider sent an invalid request ID")
        with self._permission_lock:
            if request_id in self._permissions or request_id in self._terminal_requests:
                raise TransportError("ACP provider reused an outstanding request ID")
        method = event.get("method")
        params = event.get("params")
        if method == "session/request_permission" and isinstance(params, dict):
            options = params.get("options")
            if (self.session_id and params.get("sessionId") == self.session_id
                    and isinstance(options, list) and 0 < len(options) <= 30):
                valid = [item["optionId"] for item in options if isinstance(item, dict)
                         and isinstance(item.get("optionId"), str) and item["optionId"]]
                allowed = set(valid)
                if len(valid) == len(options) == len(allowed):
                    with self._permission_lock:
                        if request_id in self._permissions or request_id in self._terminal_requests:
                            raise TransportError("ACP provider reused an outstanding permission request ID")
                        self._permissions[request_id] = (allowed, event)
                    return event
            self.transport.reply(request_id, result={"outcome": {"outcome": "cancelled"}})
            with self._permission_lock:
                self._retire(request_id)
        elif ((self._terminal_capability and method in {"terminal/create", "terminal/output", "terminal/wait_for_exit", "terminal/kill", "terminal/release"})
              or (self._terminal_input and method == "_kiro/terminal/write")):
            if not isinstance(params, dict) or not self.session_id or params.get("sessionId") != self.session_id:
                self.transport.reply(request_id, error={"code": -32602, "message": "Unknown session"})
                with self._permission_lock:
                    self._retire(request_id)
            else:
                with self._permission_lock:
                    if request_id in self._permissions or request_id in self._terminal_requests:
                        raise TransportError("ACP provider reused an outstanding request ID")
                    if len(self._terminal_requests) >= 64:
                        self.transport.reply(request_id, error={"code": -32603, "message": "Too many outstanding terminal requests"})
                        self._retire(request_id)
                    else:
                        self._terminal_requests[request_id] = event
                        return event
        else:
            self.transport.reply(request_id, error={"code": -32601, "message": "Client method not supported"})
            with self._permission_lock:
                self._retire(request_id)
        return {"method": "cofai/unsupported_request", "params": {"method": method}}

    def handle_notification(self, event: dict[str, Any]) -> None:
        """Apply model updates while the manager holds the session lock."""
        params = event.get("params")
        if (not self.session_id or event.get("method") != "session/update" or not isinstance(params, dict)
                or params.get("sessionId") != self.session_id):
            return
        update = params.get("update")
        if isinstance(update, dict) and update.get("sessionUpdate") == "config_option_update":
            config = self._parse_model_config(update.get("configOptions"))
            with self._model_lock:
                if config is None:
                    self._model_config_id = None
                    self._startup_models = None
                else:
                    self._model_config_id, self._startup_models = config
                    self._startup_models["source"] = "update"
                self._model_generation += 1

    def respond_permission(self, request_id: int | str, option_id: str | None) -> None:
        """Answer only an observed request with an option the provider offered."""
        with self._permission_lock:
            entry = self._permissions.get(request_id)
            if entry is None:
                raise ValueError("Unknown or already answered permission request")
            options, _ = entry
            if option_id is not None and option_id not in options:
                raise ValueError("Option was not offered by the ACP provider")
            outcome = ({"outcome": "cancelled"} if option_id is None else
                       {"outcome": "selected", "optionId": option_id})
            self.transport.reply(request_id, result={"outcome": outcome})
            self._retire(request_id)
            del self._permissions[request_id]

    def respond_terminal(self, request_id: int | str, expected_request: dict[str, Any], *, result: dict | None = None,
                         error: dict | None = None) -> None:
        """Reply once to a still-live terminal request of the expected method.

        A transport failure leaves delivery uncertain: callers must stop the
        session and must not retry or start another command on that basis.
        """
        if (result is None) == (error is None):
            raise ValueError("Supply exactly one terminal result or error")
        with self._permission_lock:
            if self._terminal_requests.get(request_id) is not expected_request:
                raise ValueError("Unknown, cancelled, or already answered terminal request")
            self.transport.reply(request_id, result=result, error=error)
            self._retire(request_id)
            del self._terminal_requests[request_id]

    def terminal_request_cancelled(self, request: dict[str, Any]) -> bool:
        """Check cancellation of this exact request, including before dispatch."""
        with self._permission_lock:
            return request.get("_cofai_terminal_cancelled") is _TERMINAL_CANCELLED

    def clear_pending_requests(self) -> None:
        """Forget unanswered requests once their turn is no longer active."""
        with self._permission_lock:
            for request_id in (*self._permissions, *self._terminal_requests):
                self._retire(request_id)
            self._permissions.clear()
            for request in self._terminal_requests.values():
                request["_cofai_terminal_cancelled"] = _TERMINAL_CANCELLED
            self._terminal_requests.clear()

    def clear_turn_requests(self) -> list[dict[str, Any]]:
        """Revoke uncompleted creates while preserving background terminals."""
        with self._permission_lock:
            for request_id in self._permissions:
                self._retire(request_id)
            self._permissions.clear()
            cancelled = []
            for request_id, request in list(self._terminal_requests.items()):
                if request.get("method") == "terminal/create":
                    del self._terminal_requests[request_id]
                    self._retire(request_id)
                    request["_cofai_terminal_cancelled"] = _TERMINAL_CANCELLED
                    cancelled.append(request)
            return cancelled

    def close(self) -> None:
        with self._turn_phase:
            self._phase = "closed"
            self._turn_phase.notify_all()
        self.transport.close()
