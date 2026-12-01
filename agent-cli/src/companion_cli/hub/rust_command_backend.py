"""Trusted front-end client for the local Rust command-permission service.

Starting this client is explicit. Windows execution requires a proposal that
the Rust service has already approved; other platforms may not support it yet.
"""
from __future__ import annotations

from pathlib import Path
import threading
from typing import Any

from .session_store import validate_session_name
from .transport import JsonRpcProcess, TransportError


class RustCommandBackend:
    def __init__(self, executable: Path, workspace: Path) -> None:
        executable = Path(executable).resolve(strict=True)
        workspace = Path(workspace).resolve(strict=True)
        if not executable.is_file() or not workspace.is_dir():
            raise ValueError("Expected a backend executable and workspace directory")
        self.transport = JsonRpcProcess([str(executable), str(workspace)], workspace, jsonrpc=False)
        self.capabilities: dict[str, Any] | None = None
        # The hub permits printable Unicode names up to 80 characters. The
        # private Rust protocol accepts short ASCII names. Assign independent,
        # process-local identifiers without truncation or hash collisions.
        self._session_names: dict[str, str] = {}
        self._session_names_lock = threading.Lock()

    def start(self) -> dict[str, Any]:
        self.transport.start()
        try:
            result = self._call("capabilities", {})
            if (type(result.get("version")) is not int or result.get("version") != 1
                    or type(result.get("command_execution")) is not bool
                    or result.get("approval_modes") != ["ask", "automatic", "user-only"]):
                raise TransportError("Unsupported Rust command-backend capabilities")
            if "command_status_versions" in result:
                versions = result["command_status_versions"]
                if (not isinstance(versions, list) or any(type(value) is not int for value in versions)
                        or (result["command_execution"] and 1 not in versions)):
                    raise TransportError("Unsupported Rust command status capabilities")
            if "input_proposal_versions" in result:
                versions = result["input_proposal_versions"]
                if not isinstance(versions, list) or any(type(value) is not int for value in versions):
                    raise TransportError("Unsupported Rust input proposal capabilities")
            self.capabilities = result
            return result
        except BaseException:
            self.transport.close()
            raise

    def _call(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if "session" in params:
            name = validate_session_name(params["session"])
            key = name.casefold()
            with self._session_names_lock:
                wire_name = self._session_names.get(key)
                if wire_name is None:
                    if len(self._session_names) >= 1000:
                        raise ValueError("Command backend session-name limit reached")
                    wire_name = f"session-{len(self._session_names) + 1}"
                    self._session_names[key] = wire_name
            params = {**params, "session": wire_name}
        result = self.transport.request(method, params)
        if not isinstance(result, dict):
            raise TransportError("Invalid Rust command-backend response")
        return result

    def open_session(self, session: str) -> dict[str, Any]:
        return self._call("session.open", {"session": session})

    def inspect_verification(self, report: dict[str, Any]) -> dict[str, Any]:
        return self._call('verification.inspect', {'report': report})

    def close_session(self, session: str) -> None:
        self._call("session.close", {"session": session})

    def permissions(self, session: str) -> dict[str, Any]:
        return self._call("permissions.get", {"session": session})

    def set_permissions(self, session: str, mode: str) -> dict[str, Any]:
        return self._call("permissions.set", {"session": session, "mode": mode})

    def set_permissions_when_idle(self, session: str, mode: str) -> dict[str, Any]:
        return self._call("permissions.set_if_idle", {"session": session, "mode": mode})

    def propose_agent(self, session: str, proposal: dict[str, Any]) -> dict[str, Any]:
        return self._call("command.propose_agent", {"session": session, "proposal": proposal})

    def propose_user(self, session: str, proposal: dict[str, Any]) -> dict[str, Any]:
        """Only call for an actual user submission, never for provider text."""
        return self._call("command.propose_user", {"session": session, "proposal": proposal})

    def propose_agent_with_input(self, session: str, proposal: dict[str, Any]) -> dict[str, Any]:
        """Experimental: create a distinct agent proposal for a writable pipe."""
        return self._call("experimental.command.propose_agent_with_input", {"session": session, "proposal": proposal})

    def inspect(self, session: str, proposal_id: int) -> dict[str, Any]:
        return self._call("command.inspect", {"session": session, "proposal_id": proposal_id})

    def decide(self, session: str, proposal_id: int, allow: bool) -> None:
        self._call("command.decide", {"session": session, "proposal_id": proposal_id, "allow": allow})

    def withdraw(self, session: str, proposal_id: int) -> None:
        self._call("command.withdraw", {"session": session, "proposal_id": proposal_id})

    def audit(self, session: str) -> dict[str, Any]:
        return self._call("audit.list", {"session": session})

    def list_roles(self) -> dict[str, Any]:
        return self._call("role.list", {})

    def get_role(self, name: str) -> dict[str, Any]:
        return self._call("role.get", {"name": name})

    def create_role(self, role: dict[str, Any]) -> dict[str, Any]:
        return self._call("role.create", {"role": role})

    def set_role_field(self, name: str, field: str, value: str) -> dict[str, Any]:
        return self._call("role.set", {"name": name, "field": field, "value": value})

    def remove_role(self, name: str) -> None:
        self._call("role.remove", {"name": name})

    def start_command(self, session: str, proposal_id: int) -> dict[str, Any]:
        return self._call("command.start", {"session": session, "proposal_id": proposal_id})

    def start_command_with_input(self, session: str, proposal_id: int) -> dict[str, Any]:
        """Only call after the pipe-enabled proposal has been explicitly handled."""
        return self._call("experimental.command.start_with_input", {"session": session, "proposal_id": proposal_id})

    def propose_input(self, session: str, proposal_id: int, text: str) -> dict[str, Any]:
        params = {"session": session, "proposal_id": proposal_id, "input": text}
        versions = self.capabilities.get("input_proposal_versions") if self.capabilities else None
        versioned = versions is not None
        if versioned:
            if not isinstance(versions, list) or 1 not in versions or any(type(value) is not int for value in versions):
                raise TransportError("Unsupported Rust input proposal version")
            params["version"] = 1
        result = self._call("experimental.input.propose", params)
        if versioned and (set(result) != {"version", "input_id", "state"}
                          or type(result.get("version")) is not int or result["version"] != 1
                          or type(result.get("input_id")) is not int or not 1 <= result["input_id"] <= 2**64 - 1
                          or result.get("state") not in ("pending", "approved", "denied")):
            raise TransportError("Invalid Rust input proposal result; outcome may be unknown")
        return result

    def review_input(self, session: str, proposal_id: int, input_id: int) -> dict[str, Any]:
        """Sensitive: use only for explicit user review; never log the result."""
        return self._call("experimental.input.review", {"session": session, "proposal_id": proposal_id, "input_id": input_id})

    def decide_input(self, session: str, proposal_id: int, input_id: int, allow: bool) -> dict[str, Any]:
        return self._call("experimental.input.decide", {"session": session, "proposal_id": proposal_id, "input_id": input_id, "allow": allow})

    def send_input(self, session: str, proposal_id: int, input_id: int) -> dict[str, Any]:
        return self._call("experimental.input.send", {"session": session, "proposal_id": proposal_id, "input_id": input_id})

    def withdraw_input(self, session: str, proposal_id: int, input_id: int) -> dict[str, Any]:
        return self._call("experimental.input.withdraw", {"session": session, "proposal_id": proposal_id, "input_id": input_id})

    def input_status(self, session: str, proposal_id: int, input_id: int) -> dict[str, Any]:
        return self._call("experimental.input.status", {"session": session, "proposal_id": proposal_id, "input_id": input_id})

    def acknowledge_input(self, session: str, proposal_id: int, input_id: int) -> dict[str, Any]:
        return self._call("experimental.input.acknowledge", {"session": session, "proposal_id": proposal_id, "input_id": input_id})

    def command_status(self, session: str, proposal_id: int) -> dict[str, Any]:
        result = self._call("command.status", {"session": session, "proposal_id": proposal_id})
        has_version = "version" in result
        version = result.get("version")
        advertised = self.capabilities.get("command_status_versions") if self.capabilities else None
        if ((has_version and (type(version) is not int or version != 1))
                or (isinstance(advertised, list) and 1 in advertised and not has_version)):
            raise TransportError("Unsupported or missing Rust command status version")
        return result

    def command_output(self, session: str, proposal_id: int, stream: str, offset: int, limit: int = 8192) -> dict[str, Any]:
        return self._call("command.output", {"session": session, "proposal_id": proposal_id,
                                             "stream": stream, "offset": offset, "limit": limit})

    def cancel_command(self, session: str, proposal_id: int) -> dict[str, Any]:
        return self._call("command.cancel", {"session": session, "proposal_id": proposal_id})

    def release_command(self, session: str, proposal_id: int) -> None:
        self._call("command.release", {"session": session, "proposal_id": proposal_id})

    def close(self) -> None:
        self.transport.close()
