"""Windows terminal inbox for explicit, independent provider sessions."""
from __future__ import annotations
from companion_cli.runtime_paths import native_binary, resource_path

import argparse
import json
import os
import queue
import shutil
import sys
import threading
import time
import textwrap
from collections import deque
from contextlib import nullcontext
from pathlib import Path

from .codex import CodexSession, approval_choices
from .claude import ClaudeSession
from .commands import parse
from .agent_setup import AgentSetup
from .api_controller import ApiController
from .agent_tools import AgentTools
from .youtube import YoutubeController
from .kiro import KiroSession
from .opencode import OpenCodeSession
from .pixel_art import clip_styled, load_presets, visible_width
from .display_cells import cell_width, cells, prefix_cells, split_cells, suffix_cells
from .manager import SessionManager
from .providers import load_providers, remove_provider, save_provider, validate_provider
from .provider_homes import load_provider_homes, provider_home_description, provider_home_environment, set_provider_home
from .rust_command_backend import RustCommandBackend
from .conversation_log import Conversation, ConversationWriter
from .acp_terminal import AcpTerminalBridge, DeferredAcpTerminalBridge
from .acp_terminal_coordinator import AcpTerminalCoordinator
from .user_command import TIMEOUT_MS, UserCommandRun
from .windows_profile import windows_profile_lookup
from .session_store import SessionStore, validate_session_name
from .transport import RemoteRpcError, initial_provider_transport
from companion_cli.adapters.providers import discover_providers
from companion_cli.storage.store import CompanionError

MAX_EVENTS_PER_SESSION_PER_POLL = 100
MAX_SHARE_RESPONSE_CHARS = 100_000
MAX_DISPLAY_CHUNK_CHARS = 4096


class _ActivityRecord(str):
    """A distinct in-memory occurrence that remains usable as ordinary text."""
    __slots__ = ()


class _ActivityLog(deque):
    def append(self, text: str) -> None:
        super().append(_ActivityRecord(text))

    def extend(self, values) -> None:
        for value in values:
            self.append(value)


_AUDIT_ACTIONS = {
    "mode_changed": "Permission mode changed",
    "requested": "Command requested",
    "denied_by_policy": "Command denied by policy",
    "approved_by_policy": "Command approved by policy",
    "approved_by_user_submission": "User-submitted command authorized",
    "approved": "Command approved by user",
    "denied": "Command denied by user",
    "withdrawn": "Command request withdrawn",
    "invalidated_by_policy_change": "Command request invalidated by policy change",
    "invalidated_by_close": "Command request invalidated by session close",
    "approval_consumed": "Command authorization consumed",
    "started": "Command started",
    "exited": "Command exited",
    "start_failed": "Command failed to start",
    "cancelled": "Command cancelled",
    "timed_out": "Command timed out",
    "outcome_unknown": "Command outcome unknown",
    "input_enabled": "Command input pipe enabled",
    "input_requested": "Input write requested",
    "input_denied_by_policy": "Input write denied by policy",
    "input_approved_by_policy": "Input write approved by policy",
    "input_approved": "Input write approved by user",
    "input_denied": "Input write denied by user",
    "input_withdrawn": "Input write withdrawn",
    "input_invalidated": "Input write authorization invalidated",
    "input_consumed": "Input write authorization consumed",
    "input_pipe_written": "Input accepted by pipe (child consumption unknown)",
    "input_outcome_unknown": "Input write outcome unknown",
    "closed": "Session command gate closed",
}


def safe_text(value: object) -> str:
    """Never let provider output control the terminal or its clipboard."""
    text = str(value)
    return "".join(c if c in "\n\t" or (c.isprintable() and c != "\x1b") else "?" for c in text)


def _display_request_id(value: object) -> str:
    """Keep untrusted provider IDs single-line and bounded for presentation."""
    encoded = json.dumps(str(value), ensure_ascii=True)[1:-1]
    return encoded if len(encoded) <= 80 else encoded[:80] + " [truncated]"


def format_command_audit(event: dict) -> str:
    """Display known audit metadata without command arguments or input bytes."""
    sequence, action = event.get("sequence"), event.get("action")
    number = str(sequence) if type(sequence) is int and sequence > 0 else "?"
    label = _AUDIT_ACTIONS.get(action, "Unrecognized audit event") if isinstance(action, str) else "Unrecognized audit event"
    parts = [f"#{number} {label}"]
    origin = event.get("origin")
    if origin in ("user", "agent"):
        parts.append(f"origin: {origin}")
    proposal_id = event.get("proposal_id")
    if type(proposal_id) is int and proposal_id > 0:
        kind = "input id" if isinstance(action, str) and action.startswith("input_") and action != "input_enabled" else "command id"
        parts.append(f"{kind}: {proposal_id}")
        command_id = event.get("command_id")
        if kind == "input id" and type(command_id) is int and command_id > 0:
            parts.append(f"command id: {command_id}")
    mode = event.get("mode")
    if mode in ("ask", "automatic", "user-only"):
        parts.append(f"mode at event: {mode}")
    exit_code = event.get("exit_code")
    if action == "exited" and type(exit_code) is int:
        parts.append(f"exit code: {exit_code}")
    return " | ".join(parts)


def _shorten_name(name: str, limit: int) -> str:
    """Keep both ends of a shortened name; the session index remains visible."""
    if cells(name) <= limit:
        return name
    if limit <= 2:
        return prefix_cells(name, max(0, limit - 1)) + "~"
    left = (limit - 1 + 1) // 2
    right = limit - 1 - left
    return prefix_cells(name, left) + "~" + suffix_cells(name, right)


def _workspace_label(path: str, limit: int) -> str:
    """Keep the project end visible and signal when the path is shortened."""
    if cells(path) <= limit:
        return path
    if limit <= 3:
        return "." * max(0, limit)
    return "..." + suffix_cells(path, limit - 3)


def _wrap_cells(line: str, width: int) -> list[str]:
    parts = textwrap.wrap(line.expandtabs(4), width=width, replace_whitespace=False, drop_whitespace=False) or [""]
    output: list[str] = []
    for part in parts:
        while part and cell_width(part[0]) == 0 and output:
            output[-1] += part[0]
            part = part[1:]
        if part or not output:
            output.extend(split_cells(part, width))
    return output


def detected_clis() -> list[dict]:
    """Find known commands without executing them or asserting compatibility."""
    found = discover_providers()
    profile = os.environ.get("USERPROFILE") if os.name == "nt" else None
    if profile:
        local_claude = Path(profile) / ".local" / "bin" / "claude.exe"
        for entry in found:
            if entry.get("name") == "claude" and not entry.get("available") and local_claude.is_file():
                entry["available"] = True
                entry["path"] = str(local_claude)
    return found


class Hub:
    def __init__(self, workspace: Path, *, command_backend_executable: Path | None = None,
                 plain: bool | None = None, color: bool | None = None) -> None:
        self.workspace = workspace.resolve(strict=True)
        if not self.workspace.is_dir():
            raise ValueError("Workspace must be a directory")
        self.plain = bool(os.environ.get("COFAI_PLAIN")) if plain is None else plain
        self._review_panel = None
        self._youtube = YoutubeController()
        self.color = (sys.stdout.isatty() and "NO_COLOR" not in os.environ and os.environ.get("TERM") != "dumb"
                      if color is None else color) and not self.plain
        self.manager = SessionManager(on_terminal_failure=self._on_session_failure)
        self.store = SessionStore(self.workspace)
        self._remembered_completions = set()
        self.selected = 0
        self.lines: dict[str, deque[str]] = {}
        self.system_lines: deque[str] = deque(maxlen=200)
        self.system_scroll = 0
        self.inbox_view = False
        self.inbox_scroll = 0
        self._last_inbox_render = None
        self.responses: dict[str, str] = {}
        self.current_response: dict[str, str] = {}
        self.current_truncated: set[str] = set()
        self._response_pending_cr: set[str] = set()
        self._replay_pending_cr: dict[str, str] = {}
        self._anchor_row_cache: dict[str, tuple[int, dict[int, tuple[str, int]]]] = {}
        self.response_truncated: set[str] = set()
        self.scroll: dict[str, int] = {}
        self.share_draft: tuple[str, str, str] | None = None
        self.session_providers: dict[str, str] = {}
        self.session_transports: dict[str, str] = {}
        self._new_agent_models: dict[str, object] = {}
        self._agent_setup = None
        self._api = ApiController()
        self._tools = AgentTools(self)
        self.unread: set[str] = set()
        self.tasks: dict[str, str] = {}
        self.activity: deque[str] = _ActivityLog(maxlen=200)
        self.answers: dict[tuple[str, str], dict[str, str]] = {}
        self._answer_requests: dict[tuple[str, str], dict] = {}
        self._request_handles: dict[str, tuple[str, int | str, dict]] = {}
        self._next_request_handle = 0
        self._wrap_cache_key: tuple[str | None, int, tuple[str, ...]] | None = None
        self._wrap_cache: list[str] = []
        self._wrapped_entries: list[list[str]] = []
        self.notice = "Start with /caffie for guided setup or /help for commands."
        self.draft = ""
        self._drafts: dict[str | None, str] = {}
        self._command_history: dict[str | None, deque[str]] = {}
        self._history_navigation: dict[str | None, tuple[int, str]] = {}
        self._command_backend_executable = (Path(command_backend_executable) if command_backend_executable is not None else
            native_binary("cofai-command-core"))
        self._provider_transport, self._provider_service = initial_provider_transport()
        self._command_backend_lock = threading.Lock()
        self._command_backend_start_changed = threading.Condition(self._command_backend_lock)
        self._command_backend_starts = 0
        self._disposal_threads: set[threading.Thread] = set()
        self._command_backends: dict[str, tuple[object, RustCommandBackend]] = {}
        self._command_backend_start_locks: dict[str, tuple[object, threading.Lock]] = {}
        self._command_pending: dict[str, object] = {}
        self._command_events: queue.Queue = queue.Queue(maxsize=1024)
        self._conversations = {}
        self._conversation_writer = None
        self._conversation_tokens = {}
        self._conversation_shutdown_warning = None
        self._verification_worker = None
        self._verification_results: queue.Queue = queue.Queue(maxsize=1)
        self._user_runs: dict[str, tuple[object, UserCommandRun]] = {}
        self._role_backend: RustCommandBackend | None = None
        self._role_backend_lock = threading.Lock()
        self._role_pending: object | None = None
        self._role_events: queue.Queue = queue.Queue(maxsize=16)
        self._role_draft: tuple[str, object, str, str, str] | None = None
        self._role_assignments: dict[str, tuple[object, str, str]] = {}
        self._closing = threading.Event()
        self._pixel_frames: tuple[tuple[str, ...], tuple[str, ...]] | None = None
        self._pixel_results: queue.Queue = queue.Queue(maxsize=1)
        self._pixel_loading = False
        self._pixel_source = "built-in"
        self._pixel_exe = native_binary("cofai-pixel-art")
        try:
            "▀".encode(sys.stdout.encoding or "utf-8")
            pixel_supported = True
        except (LookupError, UnicodeEncodeError):
            pixel_supported = False
        self._pixel_available = bool(self.color and sys.stdout.isatty() and pixel_supported and self._pixel_exe.is_file())
        if self._pixel_available:
            custom = os.environ.get("COFAI_CRYSTAL_ART")
            self._start_pixel_load(Path(custom) if custom else None, initial=True)

    def _start_pixel_load(self, custom_path: Path | None, *, initial: bool = False) -> None:
        if not self._pixel_available:
            raise ValueError("Color pixel art is unavailable in this terminal or the Rust renderer is not built")
        if self._pixel_loading:
            raise ValueError("Art is still loading; try again shortly")
        if custom_path is not None and not custom_path.is_absolute():
            custom_path = self.workspace / custom_path
        self._pixel_loading = True
        def load_art() -> None:
            try:
                frames = load_presets(self._pixel_exe, custom_path) if custom_path else load_presets(self._pixel_exe)
                result = (frames, str(custom_path) if custom_path else "built-in", None if initial else "Crystal art updated for this run.")
            except Exception:
                frames = None
                if initial and custom_path:
                    try:
                        frames = load_presets(self._pixel_exe)
                    except Exception:
                        pass
                message = "Custom crystal unavailable; using built-in art." if initial and custom_path else "Art could not be loaded; previous art retained."
                result = (frames, "built-in" if frames else None, message)
            self._pixel_results.put_nowait(result)
        threading.Thread(target=load_art, daemon=True, name="cof-ai-pixel-art").start()

    def names(self) -> list[str]:
        return list(self.manager.sessions)

    def active(self) -> str | None:
        names = self.names()
        if not names:
            return None
        self.selected %= len(names)
        return names[self.selected]

    def select_session(self, index: int) -> None:
        """Switch the visible composer without moving a draft between sessions."""
        names = self.names()
        if not names:
            return
        previous = self.active()
        self._drafts[previous] = self.draft
        self.selected = index % len(names)
        target = self.active()
        self.draft = self._drafts.get(target, "")
        self.unread.discard(target)

    def remember_command(self, origin: str | None, workspace: Path, text: str) -> None:
        """Retain accepted slash commands locally for this live composer only."""
        self._history_navigation.pop(origin, None)
        if (workspace != self.workspace or (origin is not None and origin not in self.manager.sessions)
                or not text.startswith("/") or text.startswith("//") or len(text) > 16000):
            return
        history = self._command_history.setdefault(origin, deque(maxlen=50))
        if not history or history[-1] != text:
            history.append(text)

    def navigate_command_history(self, older: bool) -> None:
        """Recall a command without submitting it, restoring the draft on Down."""
        name = self.active()
        history = self._command_history.get(name)
        if not history:
            return
        index, original = self._history_navigation.get(name, (len(history), self.draft))
        index = max(0, index - 1) if older else min(len(history), index + 1)
        if index == len(history):
            self.draft = original
            self._history_navigation.pop(name, None)
        else:
            self.draft = history[index]
            self._history_navigation[name] = (index, original)

    def edit_draft(self) -> None:
        """A recalled command becomes an ordinary draft when edited."""
        self._history_navigation.pop(self.active(), None)

    def _command_settings(self, name: str, operation: str, mode: str | None = None) -> None:
        """Run backend control calls away from the terminal input thread."""
        if name in self._command_pending:
            raise ValueError("Wait for this agent's command settings request to finish")
        session = self.manager.sessions[name]
        if session.closed.is_set() or session.status in {"starting", "error", "disconnected", "closed"}:
            raise ValueError("Select a live, started session for command settings")
        token = object()
        self._command_pending[name] = token

        def work() -> None:
            result = None
            error = None
            try:
                backend = self._get_command_backend(name, session)
                if self._closing.is_set() or session.closed.is_set() or session.status in {"error", "disconnected"} or self.manager.sessions.get(name) is not session:
                    return
                if operation == "get":
                    result = backend.permissions(name)
                elif operation == "set":
                    try:
                        result = backend.set_permissions_when_idle(name, mode or "")
                        if not isinstance(result, dict) or result.get("mode") != mode:
                            raise RuntimeError("Invalid permission change response")
                    except RemoteRpcError:
                        # A definite backend rejection did not apply the change.
                        raise
                    except Exception:
                        # The change may have taken effect even if its reply was
                        # lost. Stop this session and dispose its gate promptly.
                        if self.manager.fail_session(session, "Command permission change outcome is unknown; session stopped"):
                            self._schedule_backend_disposal(name, session)
                        raise
                else:
                    result = backend.audit(name)
            except Exception as exc:
                error = str(exc)
            finally:
                if not self._closing.is_set():
                    while not self._closing.is_set():
                        try:
                            self._command_events.put((name, session, token, operation, result, error), timeout=0.2)
                            break
                        except queue.Full:
                            continue

        try:
            threading.Thread(target=work, daemon=True, name=f"{name}-command-settings").start()
        except Exception:
            self._command_pending.pop(name, None)
            raise

    def _inspect_verification(self, path: Path) -> None:
        if self._verification_worker is not None:
            raise ValueError('Wait for the report inspection to finish')
        workspace = self.workspace
        def work():
            backend = None
            try:
                if not path.is_file():
                    raise ValueError('Report must be a regular file')
                with path.open('rb') as source:
                    data = source.read(8193)
                if len(data) > 8192:
                    raise ValueError('Report exceeds 8192 bytes')
                report = json.loads(data)
                backend = RustCommandBackend(self._command_backend_executable, workspace)
                capabilities = backend.start()
                if capabilities.get('verification_report_versions') != [1]:
                    raise ValueError('Rebuild Rust backend for report inspection')
                result = backend.inspect_verification(report)
                entries = ['Imported report; its origin is not authenticated.',
                           'Startup only: no model access, tool use or permissions verified.',
                           f"Provider: {result['provider']} | startup: {result['startup_status']}",
                           f"Profile lookup: {result['profile_lookup']}"]
                entries.extend(f"{item['name']}: {item['status']}" for item in result['steps'])
            except Exception as exc:
                entries = [f'Report inspection failed ({type(exc).__name__}). Check the report format and Rust build.']
            finally:
                if backend is not None:
                    backend.close()
            if not self._closing.is_set():
                self._verification_results.put_nowait((workspace, entries))
        self._verification_worker = threading.Thread(target=work, daemon=True, name='cofai-verification-inspect')
        self._verification_worker.start()

    @staticmethod
    def _role_templates() -> dict:
        path = resource_path("shared/role-templates.json")
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("templates"), dict):
            raise ValueError("Role templates are unavailable")
        return data["templates"]

    def _get_role_backend(self, workspace: Path) -> RustCommandBackend:
        with self._role_backend_lock:
            if self._closing.is_set() or self.workspace != workspace:
                raise RuntimeError("Workspace changed before the role operation")
            if self._role_backend is not None:
                return self._role_backend
            if not self._command_backend_executable.is_file():
                raise ValueError("Rust backend not built; run scripts/build-rust-backend.ps1")
            backend = RustCommandBackend(self._command_backend_executable, workspace)
            try:
                capabilities = backend.start()
                if capabilities.get("role_versions") != [1]:
                    raise ValueError("Rust role backend is unavailable; rebuild it on Windows")
                if self._closing.is_set() or self.workspace != workspace:
                    raise RuntimeError("Workspace changed before the role operation")
                self._role_backend = backend
                return backend
            except BaseException:
                backend.close()
                raise

    def _role_action(self, operation: str, args: tuple[str, ...], *, after_lookup=None) -> None:
        if self._role_pending is not None:
            raise ValueError("Wait for the current role operation to finish")
        target = self.active() if operation == "prepare" else None
        session = self.manager.sessions.get(target) if target else None
        if operation == "prepare" and session is None:
            raise ValueError("Select a live session before preparing a role")
        if operation == "prepare":
            if self._role_draft is not None:
                raise ValueError("A role is already staged; select its session and use /role apply or /role discard first")
        workspace, token = self.workspace, object()
        self._role_pending = token
        def work() -> None:
            result, error, current_mode = None, None, None
            try:
                backend = self._get_role_backend(workspace)
                if operation == "list":
                    result = backend.list_roles()
                elif operation in ("show", "prepare", "preflight"):
                    try:
                        result = backend.get_role(args[0])
                    except RemoteRpcError as exc:
                        if exc.message != 'role not found':
                            raise
                        message = f"No saved role named {args[0]} in this workspace. A template preview does not create a role."
                        if args[0] in self._role_templates():
                            message += f" Enter /role create {args[0]} {args[0]}, wait for creation to finish, then retry."
                        else:
                            message += ' Use /role list for saved roles or /role templates to choose a starter.'
                        raise ValueError(message) from exc
                    if operation == "prepare" and session is not None and target is not None:
                        try:
                            current_mode = self._get_command_backend(target, session).permissions(target).get("mode")
                        except Exception:
                            current_mode = None
                elif operation == "create":
                    templates = self._role_templates()
                    template = templates.get(args[1].casefold())
                    if not isinstance(template, dict):
                        raise ValueError("Unknown role template; use /role templates")
                    result = backend.create_role({**template, "version": 1, "name": args[0]})
                elif operation == "set":
                    result = backend.set_role_field(args[0], args[1].casefold(), args[2])
                elif operation == "remove":
                    backend.remove_role(args[0])
                    result = {}
                else:
                    raise ValueError("Unknown role operation")
            except Exception as exc:
                error = str(exc)
            if not self._closing.is_set():
                try:
                    self._role_events.put_nowait((token, workspace, operation, target, session, result, error, current_mode, after_lookup, args))
                except queue.Full:
                    pass
        try:
            threading.Thread(target=work, daemon=True, name="cofai-role-operation").start()
        except BaseException:
            self._role_pending = None
            raise

    def _poll_roles(self) -> bool:
        try:
            token, workspace, operation, target, session, result, error, current_mode, after_lookup, args = self._role_events.get_nowait()
        except queue.Empty:
            return False
        if self._role_pending is not token:
            return False
        self._role_pending = None
        if self.workspace != workspace:
            return False
        if error is not None:
            self._show_list("Role error", [error])
            return True
        if operation == "list":
            roles = result.get("roles") if isinstance(result, dict) else None
            if not isinstance(roles, list):
                self._show_list("Role error", ["Invalid backend response"])
            else:
                self._show_list("Workspace roles", [f"{item.get('name', '')}: {item.get('title', '')}" for item in roles if isinstance(item, dict)])
        elif operation == "remove":
            self.notice = "Role removed from this workspace."
        else:
            role = result.get("role") if isinstance(result, dict) else None
            fields = ("name", "title", "mission", "behavior", "boundaries", "instructions")
            recommendation = role.get("recommended_mode", "ask") if isinstance(role, dict) else None
            if (not isinstance(role, dict) or not all(isinstance(role.get(field), str) for field in fields)
                    or not args or role.get("name") != args[0]
                    or recommendation not in {"ask", "automatic", "user-only"}):
                self._show_list("Role error", ["Invalid backend response"])
                return True
            if operation == "preflight":
                try:
                    content = (f"Role: {role['title']}\nMission: {role['mission']}\nBehavior: {role['behavior']}\n"
                               f"Boundaries: {role['boundaries']}\nInstructions: {role['instructions']}")
                    if safe_text(content) != content:
                        raise ValueError("Role contains characters that cannot be displayed exactly")
                    if self._role_draft is not None or after_lookup is None:
                        raise ValueError("Role setup changed while checking the role")
                    after_lookup()
                except (ValueError, OSError, RuntimeError, KeyError, CompanionError) as exc:
                    self._show_list("Role error", [str(exc)])
                return True
            if operation == "prepare":
                if (target is None or self.manager.sessions.get(target) is not session or session.closed.is_set()
                        or session.status in {"error", "disconnected"}):
                    self._show_list("Role error", ["The target session is no longer available"])
                    return True
                content = (f"Role: {role['title']}\nMission: {role['mission']}\nBehavior: {role['behavior']}\n"
                           f"Boundaries: {role['boundaries']}\nInstructions: {role['instructions']}")
                if safe_text(content) != content:
                    self._show_list("Role error", ["Role contains characters that cannot be displayed exactly"])
                    return True
                self._role_draft = (target, session, role["name"], content, recommendation)
                display_mode = current_mode if current_mode in {"ask", "automatic", "user-only"} else "unavailable"
                self._append_review(target, ["[Role instructions staged; review below and use /role apply or /role discard]",
                    safe_text(content), f"[Role recommends Cof-Ai command mode: {recommendation}; session mode when checked: {display_mode}. No change applied.]",
                    "[Use /agent permissions MODE to explicitly change session command permissions]"])
                self.notice = f"Role staged for {target}; no instructions sent yet."
                if target != self.active():
                    self.unread.add(target)
            else:
                self._show_list("Workspace role", [*[f"{field}: {role[field]}" for field in fields],
                                                   f"recommended_mode: {recommendation} (does not grant permissions)"])
        return True

    def _get_command_backend(self, name: str, session: object) -> RustCommandBackend:
        """Start at most one backend per session without blocking other agents."""
        with self._command_backend_lock:
            if self._closing.is_set() or session.closed.is_set() or session.status in {"error", "disconnected"} or self.manager.sessions.get(name) is not session:
                raise RuntimeError("Agent session is closed")
            lock_entry = self._command_backend_start_locks.get(name)
            if lock_entry is None or lock_entry[0] is not session:
                lock_entry = (session, threading.Lock())
                self._command_backend_start_locks[name] = lock_entry
        with lock_entry[1]:
            old_backend = None
            with self._command_backend_lock:
                if self._closing.is_set() or session.closed.is_set() or session.status in {"error", "disconnected"} or self.manager.sessions.get(name) is not session:
                    raise RuntimeError("Agent session is closed")
                entry = self._command_backends.get(name)
                if entry is not None and entry[0] is not session:
                    old_backend = entry[1]
                    del self._command_backends[name]
                    entry = None
            if old_backend is not None:
                old_backend.close()
            if entry is not None:
                return entry[1]
            if not self._command_backend_executable.is_file():
                raise ValueError("Rust backend not built; run PowerShell with -ExecutionPolicy Bypass -File scripts/build-rust-backend.ps1")
            with self._command_backend_start_changed:
                if self._closing.is_set() or session.closed.is_set() or self.manager.sessions.get(name) is not session:
                    raise RuntimeError("Agent session is closed")
                self._command_backend_starts += 1
            try:
                backend = RustCommandBackend(self._command_backend_executable, self.workspace)
                try:
                    backend.start()
                    with self._command_backend_lock:
                        stale = self._closing.is_set() or session.closed.is_set() or session.status in {"error", "disconnected"} or self.manager.sessions.get(name) is not session
                    if stale:
                        raise RuntimeError("Agent session is closed")
                    backend.open_session(name)
                except BaseException:
                    backend.close()
                    raise
                with self._command_backend_lock:
                    stale = self._closing.is_set() or session.closed.is_set() or session.status in {"error", "disconnected"} or self.manager.sessions.get(name) is not session
                    if not stale:
                        self._command_backends[name] = (session, backend)
                if stale:
                    backend.close()
                    raise RuntimeError("Agent session is closed")
                return backend
            finally:
                with self._command_backend_start_changed:
                    self._command_backend_starts -= 1
                    self._command_backend_start_changed.notify_all()

    def _dispose_command_backend(self, name: str, session: object) -> None:
        with self._command_backend_lock:
            entry = self._command_backends.get(name)
            if entry is not None and entry[0] is session:
                del self._command_backends[name]
            else:
                entry = None
            lock_entry = self._command_backend_start_locks.get(name)
            if lock_entry is not None and lock_entry[0] is session:
                del self._command_backend_start_locks[name]
        if entry is not None:
            entry[1].close()

    def _schedule_backend_disposal(self, name: str, session: object) -> None:
        def dispose() -> None:
            try:
                self._dispose_command_backend(name, session)
            finally:
                with self._command_backend_lock:
                    self._disposal_threads.discard(threading.current_thread())
        worker = threading.Thread(target=dispose, daemon=True, name=f"{name}-command-backend-close")
        with self._command_backend_lock:
            self._disposal_threads.add(worker)
            worker.start()

    def _on_session_failure(self, session: object) -> None:
        """Dispose command resources without waiting for the terminal to poll."""
        entry = self._user_runs.get(session.name)
        if entry is not None and entry[0] is session:
            entry[1].close()
        self._dispose_command_backend(session.name, session)

    def _start_user_command(self, name: str, argv: tuple[str, ...]) -> None:
        session = self.manager.sessions[name]
        if session.closed.is_set() or session.status in {"starting", "error", "disconnected"}:
            raise ValueError("Select a live, started session for the command")
        if name in self._user_runs:
            raise ValueError("Wait for the current user command to finish")
        if not argv:
            raise ValueError("Use /run EXECUTABLE [ARGUMENTS...]")
        timeout_ms = TIMEOUT_MS
        if argv[0] == "--timeout":
            if (len(argv) < 4 or argv[2] != "--" or not argv[1].isascii() or not argv[1].isdigit()
                    or len(argv[1]) > 4 or not 1 <= int(argv[1]) <= 3600):
                raise ValueError("Use /run --timeout SECONDS -- EXECUTABLE [ARGUMENTS...] (1-3600 seconds)")
            timeout_ms = int(argv[1]) * 1000
            argv = argv[3:]

        def emit(event: dict) -> None:
            SessionManager._emit(session, {**event, "_user_run": run})

        def fatal(reason: str) -> None:
            self.manager.fail_session(session, reason)

        run = UserCommandRun(lambda: self._get_command_backend(name, session), name, emit, fatal)
        self._user_runs[name] = (session, run)
        try:
            run.start(list(argv), timeout_ms=timeout_ms)
        except BaseException:
            self._user_runs.pop(name, None)
            run.close()
            raise
        self.lines[name].append(f"[User command submitted; direct arguments, no shell added; timeout {timeout_ms // 1000}s]")

    def _terminal_coordinator(self, session: object, *, input_pipe: bool = False) -> AcpTerminalCoordinator:
        """Create a session-owned coordinator; backend startup stays off UI threads."""
        name = session.name
        def create_bridge() -> AcpTerminalBridge:
            backend = self._get_command_backend(name, session)
            if not backend.capabilities or backend.capabilities.get("command_execution") is not True:
                raise RuntimeError("The Rust backend does not support command execution on this platform")
            provider_id = session.adapter.session_id
            if not provider_id:
                raise RuntimeError("Provider session ID is not confirmed")
            return AcpTerminalBridge(backend, name, provider_id, self.workspace, input_pipe=input_pipe)

        def approval(request: dict, proposal: object) -> None:
            with session.lock:
                if (session.closed.is_set() or session.status in {"error", "disconnected"}
                        or self.manager.sessions.get(name) is not session
                        or session.adapter.terminal_request_cancelled(request)):
                    raise RuntimeError("Terminal request is no longer active")
                if request["id"] in session.approvals:
                    raise RuntimeError("Conflicting terminal approval ID")
                request["_cofai_command_preview"] = {"argv": list(proposal.argv), "cwd": proposal.cwd,
                                                     "env_names": list(proposal.env_names),
                                                     "stdin": "writable pipe" if proposal.input_pipe else "closed"}
                request["_cofai_command_environment"] = proposal.env_values
                session.approvals[request["id"]] = request
                if not SessionManager._emit(session, {"type": "terminal_approval", "request": request}):
                    raise RuntimeError("Could not publish terminal approval")

        def input_approval(request: dict, proposal: object, review: str) -> None:
            with session.lock:
                if (session.closed.is_set() or session.status in {"error", "disconnected"}
                        or self.manager.sessions.get(name) is not session
                        or session.adapter.terminal_request_cancelled(request)):
                    raise RuntimeError("Terminal input request is no longer active")
                if request["id"] in session.approvals:
                    raise RuntimeError("Conflicting terminal approval ID")
                request["_cofai_input_preview"] = {"terminal": request["params"]["terminalId"],
                                                   "bytes": proposal.byte_count, "escaped_input": review}
                session.approvals[request["id"]] = request
                if not SessionManager._emit(session, {"type": "terminal_input_approval", "request": request,
                                                      "bytes": proposal.byte_count}):
                    raise RuntimeError("Could not publish terminal input approval")

        def input_invalidated(request: dict) -> None:
            with session.lock:
                if session.approvals.get(request.get("id")) is request:
                    del session.approvals[request["id"]]
                    SessionManager._emit(session, {"type": "terminal_input_invalidated"})

        def fatal(reason: str) -> None:
            self.manager.fail_session(session, reason)

        def rejected() -> None:
            SessionManager._emit(session, {"type": "terminal_rejected"})

        def activity(state: str, details: dict) -> None:
            SessionManager._emit(session, {"type": "agent_command_activity", "state": state, **details})

        return AcpTerminalCoordinator(DeferredAcpTerminalBridge(create_bridge), session.adapter, approval, fatal,
                                      rejected=rejected, activity=activity, input_approval=input_approval,
                                      input_invalidated=input_invalidated)

    def _poll_command_settings(self) -> bool:
        changed = False
        for _ in range(100):
            try:
                name, session, token, operation, result, error = self._command_events.get_nowait()
            except queue.Empty:
                break
            if self._command_pending.get(name) is not token:
                continue
            del self._command_pending[name]
            if self.manager.sessions.get(name) is not session or session.closed.is_set() or session.status in {"error", "disconnected"}:
                continue
            changed = True
            if error is not None:
                self.lines[name].append(f"[Command settings error] {safe_text(error)}")
                if name == self.active():
                    self.notice = "Command settings unavailable; see the session above."
            elif operation in ("get", "set"):
                mode = result.get("mode") if isinstance(result, dict) else None
                if mode not in ("ask", "automatic", "user-only"):
                    self.lines[name].append("[Command settings error] Invalid backend response")
                else:
                    self.lines[name].append(f"[Cof-Ai command permission] {mode}")
                    self.lines[name].append("[Applies to this live session only; closing the session resets it]")
                    if getattr(session, "terminal_coordinator", None) is not None:
                        self.lines[name].append("[Applies to Cof-Ai terminal callbacks; provider permissions remain separate]")
                    else:
                        self.lines[name].append("[Agent command callbacks are not connected for this session; provider permissions are separate]")
                    if operation == "set":
                        self.activity.append(f"{name}: Cof-Ai command permission set to {mode}")
                    if name == self.active():
                        self.notice = f"Cof-Ai command permission: {mode}."
            else:
                events = result.get("events") if isinstance(result, dict) else None
                if not isinstance(events, list):
                    self.lines[name].append("[Command audit error] Invalid backend response")
                else:
                    self.lines[name].append(f"[Cof-Ai command audit for {safe_text(name)}: latest 200 events, in memory for this live session]")
                    for event in events:
                        if isinstance(event, dict):
                            self.lines[name].append(format_command_audit(event))
                    if not events:
                        self.lines[name].append("(no command activity)")
                    if name == self.active():
                        self.notice = f"Command audit: {len(events)} events."
            if name != self.active():
                self.unread.add(name)
        return changed

    def _finish_conversation(self, name, session) -> None:
        # Freeze publication before draining already-captured conversation.
        # This deliberately does not process approval or command callbacks.
        with session.lock:
            session.closed.set()
        if name not in self._conversations:
            return
        for _ in range(session.events.qsize()):
            try:
                event = session.events.get_nowait()
            except queue.Empty:
                break
            chunk = self._conversation_delta(event)
            if chunk is not None:
                self._append_response(name, chunk)
            if event.get('type') == 'completed':
                final = event.get('final_text')
                if not self.current_response.get(name) and name not in self._response_pending_cr and isinstance(final, str):
                    self._append_response(name, final)
        self._flush_response_cr(name)

    def close(self) -> None:
        self._closing.set()
        errors = []
        error_lock = threading.Lock()
        def attempt(action, *args, **kwargs):
            try:
                return action(*args, **kwargs)
            except Exception as error:
                with error_lock:
                    errors.append(error)
                return None
        attempt(self._tools.close)
        attempt(self._api.close)
        for name, session in tuple(self.manager.sessions.items()):
            attempt(self._finish_conversation, name, session)
        if self._conversation_writer is not None:
            # Finish a pending history load before taking the final snapshot;
            # otherwise quitting during resume could omit new conversation.
            if attempt(self._conversation_writer.flush, timeout=2):
                attempt(self._poll_logs, schedule=False)
            else:
                self._conversation_shutdown_warning = 'Local log work is still pending; shutdown may omit latest updates.'
            for name, log in tuple(self._conversations.items()):
                attempt(self._queue_log, name, log, force=True)
            if not attempt(self._conversation_writer.close):
                self.notice = 'Local log shutdown timed out; latest updates may not be saved.'
                self._conversation_shutdown_warning = self.notice
            attempt(self._poll_logs, schedule=False)
        if self._verification_worker is not None:
            attempt(self._verification_worker.join, timeout=2)
        for _, run in tuple(self._user_runs.values()):
            attempt(run.close)
        def dispose() -> None:
            with self._command_backend_start_changed:
                # Startups already in flight must finish their stale-backend
                # cleanup before shutdown returns, within a bounded wait.
                self._command_backend_start_changed.wait_for(lambda: self._command_backend_starts == 0, timeout=2)
                entries = list(self._command_backends.values())
                self._command_backends.clear()
                self._command_backend_start_locks.clear()
            for _, backend in entries:
                attempt(backend.close)
            with self._role_backend_lock:
                role_backend, self._role_backend = self._role_backend, None
            if role_backend is not None:
                attempt(role_backend.close)
        attempt(self.manager.close)
        worker = threading.Thread(target=lambda: attempt(dispose), daemon=True, name="cofai-command-backend-close")
        try:
            worker.start()
        except (RuntimeError, OSError) as error:
            with error_lock:
                errors.append(error)
            # Resource exhaustion must not skip already-owned backend cleanup.
            attempt(dispose)
        else:
            attempt(worker.join, timeout=4)
        with self._command_backend_lock:
            pending = tuple(self._disposal_threads)
        deadline = time.monotonic() + 2
        for thread in pending:
            attempt(thread.join, timeout=max(0, deadline - time.monotonic()))
        with error_lock:
            if errors:
                raise errors[0]

    def _request_handle(self, name: str, request_id: int | str, request: dict) -> str:
        """Assign a never-reused handle to this particular pending request.

        The caller holds the session lock. Request object identity prevents a
        recycled provider ID from inheriting a previous handle.
        """
        session = self.manager.sessions[name]
        for handle, (owner, key, original) in list(self._request_handles.items()):
            if owner == name and session.approvals.get(key) is not original:
                del self._request_handles[handle]
            elif owner == name and key == request_id and original is request:
                return handle
        self._next_request_handle += 1
        handle = f"@{self._next_request_handle}"
        self._request_handles[handle] = (name, request_id, request)
        return handle

    def _resolve_request(self, name: str, token: str) -> tuple[int | str, dict]:
        session = self.manager.sessions[name]
        with session.lock:
            entry = self._request_handles.get(token)
            matches = [(key, request) for key, request in session.approvals.items() if str(key) == token]
            if entry and entry[0] == name and session.approvals.get(entry[1]) is entry[2]:
                if len(matches) > 1 or (matches and (matches[0][0] != entry[1] or matches[0][1] is not entry[2])):
                    raise ValueError("Ambiguous request ID; use the other request handle")
                return entry[1], entry[2]
            if token.startswith("@") and token[1:].isdigit():
                raise ValueError("Not pending here; use /requests")
            if len(matches) != 1:
                raise ValueError("Pending request ID not found in selected session")
            return matches[0]

    def _prune_request_references(self, name: str, session: object) -> None:
        """Drop UI references once the exact request is no longer pending."""
        if not hasattr(session, "lock") or not hasattr(session, "approvals"):
            return
        with session.lock:
            for handle, (owner, key, original) in list(self._request_handles.items()):
                if owner == name and session.approvals.get(key) is not original:
                    del self._request_handles[handle]
            for key, original in list(self._answer_requests.items()):
                if key[0] == name and not any(str(request_id) == key[1] and request is original
                                              for request_id, request in session.approvals.items()):
                    self._answer_requests.pop(key, None)
                    self.answers.pop(key, None)

    def _remember_completed_session(self, name, session):
        provider = self.session_providers.get(name)
        if (not provider or not session.session_id or session.provider == 'api'
                or getattr(session.adapter, 'supports_resume', True) is False
                or (session.provider == 'claude' and not getattr(session.adapter, 'session_confirmed', False))):
            return
        key = (str(self.store.path), provider, session.session_id)
        if key in self._remembered_completions:
            return
        # One bounded attempt per identity. Never overwrite a different saved
        # conversation or recreate an explicitly forgotten record on every turn.
        self._remembered_completions.add(key)
        try:
            self.store.save(name, provider, session.session_id)
            self.lines[name].append(f'[Session remembered; continue later with /resume "{safe_text(name)}"]')
        except Exception as error:
            self.lines[name].append('[Session could not be remembered] ' + safe_text(str(error)) + '. Use /save-session to retry.')

    def add(self, provider_name: str, name: str, resume_id: str | None = None, model: str | None = None, *, trust_workspace: bool = False, terminal_enabled: bool = False, terminal_input: bool = False, provider_transport: tuple[str, Path | None] | None = None, agent_tools: list[str] | None = None) -> None:
        name = validate_session_name(name)
        previous = self.active()
        if any(existing.casefold() == name.casefold() for existing in self.names()):
            raise ValueError("Session name already exists")
        providers = load_providers()
        provider = providers.get(provider_name.casefold())
        if provider is None:
            raise ValueError("Provider not found. Use /providers or /provider add NAME PATH acp")
        mcp_options, manager_options = {}, {}
        if agent_tools is not None:
            if provider.protocol != 'acp':
                raise ValueError('--tools startup integration requires ACP; API parents use /tool grant, other CLIs use /tool bridge')
            servers, bind = self._tools.prepare_acp(name, agent_tools)
            mcp_options = {'mcp_servers': servers}
            manager_options = {'on_created': bind}
        if provider.protocol == 'api':
            if resume_id or terminal_enabled or terminal_input or trust_workspace:
                raise ValueError('API chat does not support remote resume, provider tools or terminal callbacks')
            from .api_workflows import load_workflows
            from .api_session import ApiSession
            config = load_workflows()[provider.name]
            factory = lambda: ApiSession(self._command_backend_executable, self.workspace,
                config['endpoint'], config['key_env'], model or config['model'])
            self.manager.add(name, factory, provider='api')
            self.lines[name] = deque(maxlen=2000)
            self.responses[name] = ''
            self.current_response[name] = ''
            self.scroll[name] = 0
            self.session_providers[name] = provider.name
            self.session_transports[name] = 'rust HTTP'
            self._drafts[previous] = self.draft
            self.selected = self.names().index(name)
            self.draft = self._drafts.get(name, '')
            self.lines[name].append('[API chat: Rust HTTP; ready means local configuration only, not authenticated model access]')
            self.lines[name].append(f"[Destination: {config['endpoint']} | key variable: {config['key_env']} | requests may incur charges]")
            self.lines[name].append('[Text-only, buffered replies; no model tools, remote cancellation or remote session restoration]')
            self.notice = f'Starting {name}; each submitted message authorizes an API request.'
            return
        validate_provider(provider.name, provider.executable, provider.protocol, provider.args)
        home = load_provider_homes().get(provider.name)
        environment = provider_home_environment(provider, home)
        transport, service = provider_transport if provider_transport is not None else (self._provider_transport, self._provider_service)
        if terminal_input and not terminal_enabled:
            raise ValueError("Terminal input requires terminal callbacks")
        if terminal_enabled and provider.protocol != "acp":
            raise ValueError("--terminal is currently available only for ACP providers")
        if terminal_enabled and (os.name != "nt" or not self._command_backend_executable.is_file()):
            raise ValueError("--terminal requires Windows and a built Rust backend")
        if provider.protocol == "claude":
            if not trust_workspace:
                raise ValueError("Claude headless mode skips workspace trust; use --trust-workspace only for a trusted project")
            factory = lambda: ClaudeSession(provider.executable, self.workspace, resume_id=resume_id, model=model, env_overrides=environment,
                                            transport=transport, rust_service=service)
            kind = "claude"
        elif provider.protocol == "codex":
            factory = lambda: CodexSession(provider.executable, self.workspace, resume_id=resume_id, model=model, env_overrides=environment,
                                           transport=transport, rust_service=service)
            kind = "codex"
        else:
            if model and not provider.builtin_kiro:
                raise ValueError("Model selection for custom ACP providers is not supported yet")
            session_type = OpenCodeSession if provider.builtin_opencode else KiroSession
            factory = lambda: session_type(provider.executable, self.workspace, resume_id=resume_id, model=model, launch_args=provider.args, env_overrides=environment, terminal_capability=terminal_enabled, terminal_input=terminal_input, transport=transport, rust_service=service, **mcp_options)
            kind = "kiro"
        self.lines[name] = deque(maxlen=2000)
        self.responses[name] = ""
        self.current_response[name] = ""
        self.scroll[name] = 0
        self.session_providers[name] = provider.name
        try:
            if terminal_enabled:
                self.manager.add(name, factory, provider=kind, terminal_factory=lambda session: self._terminal_coordinator(session, input_pipe=terminal_input), **manager_options)
            else:
                self.manager.add(name, factory, provider=kind, **manager_options)
        except Exception:
            del self.lines[name]
            del self.responses[name]
            del self.current_response[name]
            del self.scroll[name]
            del self.session_providers[name]
            raise
        self._drafts[previous] = self.draft
        self.selected = self.names().index(name)
        self.draft = self._drafts.get(name, "")
        self.notice = f"Starting {name} ({provider.name})."
        selected = ("rust (experimental)" if transport == "rust" or
                    (transport == "environment" and os.environ.get("COFAI_EXPERIMENTAL_RUST_PROVIDER_SERVICE")) else "python")
        self.session_transports[name] = selected
        self.lines[name].append(f"[Provider transport: {selected}; fixed for this session]")
        if terminal_enabled:
            self.lines[name].append("[Experimental terminal callbacks: writable input pipes; not a pseudoterminal]" if terminal_input else
                                    "[Experimental Cof-Ai terminal callbacks: non-interactive commands only]")
            self.lines[name].append("[Cof-Ai command policy covers these callbacks only; provider-owned tools use separate permissions]")

    def _conversation(self, name):
        session = self.manager.sessions[name]
        current = self._conversations.get(name)
        if current is None or current.session is not session:
            current = Conversation(session)
            self._conversations[name] = current
        return current

    def _log_message(self, name, speaker, text, *, stream=False):
        if name not in self.manager.sessions:
            return
        self._conversation(name).append(speaker, safe_text(text), stream=stream)

    def _enable_log(self, name, *, load=False, identity=None):
        log = self._conversation(name)
        if log.loading:
            raise ValueError('Wait for saved local history to load')
        if log.token is None:
            log.token = object()
            log.root = self.store.path.parent
            log.identity = identity or (self.session_providers[name], self.manager.sessions[name].session_id)
            self._conversation_tokens[log.token] = (name, log)
        if self._conversation_writer is None:
            self._conversation_writer = ConversationWriter(self._command_backend_executable)
        if load:
            log.loading = True
            try:
                self._conversation_writer.submit('load', log.token, log.root, log.identity)
            except Exception:
                # A load not queued must not leave the session permanently
                # waiting or auto-save over history that has not been read.
                log.loading = False
                self._conversation_tokens.pop(log.token, None)
                log.token = None
                raise
        else:
            self._queue_log(name, log, force=True)

    def _queue_log(self, name, log, *, force=False):
        if log.token is None or log.loading or log.generation == log.saved_generation:
            return
        now = time.monotonic()
        if not force and now - log.last_submit < .5:
            return
        self._conversation_writer.submit('save', log.token, log.root, log.identity, log.snapshot(name))
        log.saved_generation = log.generation
        log.last_submit = now

    def _poll_logs(self, *, schedule=True):
        changed = False
        writer = self._conversation_writer
        if writer is None:
            return False
        while True:
            try:
                action, token, result, error = writer.results.get_nowait()
            except queue.Empty:
                break
            record = self._conversation_tokens.get(token)
            if record is None:
                continue
            name, log = record
            if action == 'retired':
                self._conversation_tokens.pop(token, None)
                continue
            current = self.manager.sessions.get(name) is log.session
            if error is not None:
                log.token = None
                log.loading = False
                self._conversation_tokens.pop(token, None)
                writer.release(token)
                message = '[Local conversation log failed; session metadata is separate] ' + safe_text(error)
                if current:
                    self.lines[name].append(message)
                else:
                    self.system_lines.append(message)
                self.notice = 'Local log unavailable; see the error. Session metadata was not undone.'
                self._conversation_shutdown_warning = 'Some local conversation updates could not be saved; session metadata is separate.'
                changed = True
            elif action == 'load':
                if log.token is not token:
                    continue
                log.loading = False
                snapshot = result.get('snapshot')
                if snapshot is not None:
                    prior = snapshot['entries']
                    log.entries = list(prior) + log.entries
                    log.truncated = log.truncated or snapshot['truncated']
                    log.trim()
                    log.generation += 1
                if not current:
                    self._queue_log(name, log, force=True)
                    log.entries.clear()
                    log._bytes = 0
                    writer.release(token)
                    continue
                if snapshot is not None:
                    history = ['[LOCAL HISTORY: saved conversation; not a live provider response]']
                    if snapshot['truncated']:
                        history.append('[LOCAL HISTORY: older conversation was trimmed]')
                    history.extend('[LOCAL HISTORY] ' + safe_text(entry) for entry in prior)
                    existing = list(self.lines[name])
                    capacity = self.lines[name].maxlen or len(history) + len(existing)
                    room = max(0, capacity - len(existing) - 1)
                    if len(existing) < capacity:
                        marker = history[0]
                        if room < len(history) - 1:
                            marker = '[LOCAL HISTORY: display trimmed to preserve current output; not a live response]'
                        restored = [marker] + (history[1:][-room:] if room else []) + existing
                        self.lines[name].clear()
                        self.lines[name].extend(restored)
                    self.notice = 'Local history loaded; provider connection status is shown separately.'
                    changed = True
            elif action == 'save' and current:
                if not getattr(log, 'announced', False):
                    self.lines[name].append('[Local conversation log saved; future conversation updates are saved in plaintext. Bounded history only.]')
                    log.announced = True
                    changed = True
            elif action == 'remove':
                self._conversation_tokens.pop(token, None)
                writer.release(token)
                self.system_lines.append('[Local conversation log removed; provider history is unchanged]')
                changed = True
        if schedule:
            for name, log in list(self._conversations.items()):
                if self.manager.sessions.get(name) is log.session:
                    try:
                        self._queue_log(name, log)
                    except (ValueError, RuntimeError) as exc:
                        log.token = None
                        self.lines[name].append('[Local log stopped] ' + safe_text(str(exc)))
                        changed = True
        return changed

    def _finish_submission(self, name, task, display, logs, notice):
        """Update local presentation after acceptance; never invite a resend."""
        self.notice = notice
        try:
            self.scroll[name] = 0
            self._anchor_row_cache.pop(name, None)
            self.responses[name] = ''
            self.response_truncated.discard(name)
            self.current_response[name] = ''
            self.current_truncated.discard(name)
            self.lines[name].append(display)
            self.inbox_view = False
            for speaker, content in logs:
                self._log_message(name, speaker, content)
            self._record_task(name, task)
        except Exception as error:
            self.notice = (notice + ' local display/log update failed: ' + safe_text(str(error))
                           + '. Do not resend automatically; provider outcome is not confirmed.')

    def submit(self, text: str) -> bool:
        try:
            # Consume queued completion/output before starting another turn;
            # otherwise late UI processing can attach it to the next response.
            self.poll()
            command = parse(text)
            if (command is not None and command.name == 'agent' and command.arguments[:1] == ('new',)
                    and text.split(maxsplit=1)[0].casefold() == '/new'
                    and not any(value.startswith('--') for value in command.arguments)):
                if self._agent_setup is not None:
                    raise ValueError('Finish the current setup or use /setup cancel first')
                if self._role_pending is not None or self._role_draft is not None:
                    raise ValueError('Finish or discard the staged role before guided setup')
                values = command.arguments[1:]
                if len(values) > 2 or any(value.startswith('--') for value in values):
                    raise ValueError('Use /new agent [PROVIDER] [NAME]; advanced flags remain available with /agent new')
                setup = AgentSetup()
                if values:
                    if values[0].casefold() not in load_providers():
                        raise ValueError('Provider not found. Use /providers or /provider add.')
                    setup.provider = values[0].casefold()
                    setup.name = validate_session_name(values[1] if len(values) == 2 else setup.provider)
                    if any(name.casefold() == setup.name.casefold() for name in self.names()):
                        raise ValueError('Session name already exists; choose /new agent PROVIDER NAME')
                    setup.stage = 'context'
                self._agent_setup = setup
                setup.show(self)
                return True
            if self._agent_setup is not None:
                handled = self._agent_setup.handle(self, text, command)
                if handled is not None:
                    return handled
            elif command is not None and command.name == 'setup':
                raise ValueError('Start guided setup with /new agent [PROVIDER] [NAME]')
            if command is None:
                name = self.active()
                if name is None:
                    raise ValueError("Create a session first: /agent new codex")
                if not self.manager.sessions[name].events.empty():
                    raise ValueError("Still displaying earlier session activity; please send again shortly")
                message = text[1:] if text.startswith("//") else text
                from .caffie_tools import guide as caffie_tool_guide
                tool_guide = caffie_tool_guide(self, name)
                self.manager.send(name, (tool_guide + '\nUser message:\n' + message) if tool_guide else message)
                logs = ([('Cof-Ai tool context', tool_guide)] if tool_guide else []) + [('You', message)]
                self._finish_submission(name, message, f"You: {safe_text(message)}", logs,
                                        f'Message submitted to {name}.')
                return True
            args = command.arguments
            if command.name not in ("inbox", "agent"):
                self.inbox_view = False
            if command.name == 'manual':
                from .manual import command as manual_command
                manual_command(self, args)
            elif command.name == 'image':
                from .image_input import command as image_command
                image_command(self, args)
            elif command.name == 'youtube':
                self._youtube.command(self, args)
            elif command.name == 'app':
                from .creative_apps import command as app_command
                app_command(self, args)
            elif command.name in ('tool', 'workflow'):
                self._tools.command(command.name, args)
            elif command.name == 'api':
                self._api.command(self, args)
            elif command.name in ('caffie', 'coffi'):
                if len(args) > 1:
                    raise ValueError('Use /caffie [PROVIDER|forget|tools]')
                if args and args[0].casefold() == 'tools':
                    if self._agent_setup is not None:
                        raise ValueError('Finish or cancel guided setup before refreshing tool access')
                    from .caffie_tools import refresh
                    refresh(self, self.active())
                    return True
                from . import caffie_preferences
                if args and args[0].casefold() == 'forget':
                    caffie_preferences.save(None)
                    self.notice = 'Remembered Caffie provider cleared. Existing sessions are unchanged.'
                    return True
                if self._agent_setup is not None:
                    raise ValueError('Finish the current setup or use /setup cancel first')
                if not args:
                    existing = next((n for n in self.names() if n.casefold() == 'caffie'), None)
                    if existing is not None:
                        self.select_session(self.names().index(existing))
                        self.notice = 'Selected the existing Caffie session. No new prompt sent.'
                        return True
                if self._role_pending is not None or self._role_draft is not None:
                    raise ValueError('Finish or discard the staged role before guided setup')
                setup = AgentSetup(name='Caffie', preset_template='caffie')
                remembered = None
                preference_note = ''
                if not args:
                    try:
                        remembered = caffie_preferences.load()
                        if remembered and remembered not in load_providers():
                            remembered = None
                            preference_note = 'Saved provider is unavailable; choose an installed provider.'
                    except Exception:
                        preference_note = 'Saved Caffie preference could not be read; choose a provider.'
                if args or remembered:
                    from .commands import Command
                    setup.handle(self, '', Command('setup', ('provider', args[0] if args else remembered)))
                else:
                    setup.show(self)
                self._agent_setup = setup
                if remembered:
                    self.notice = f'Using remembered provider {remembered}. Review Caffie instructions, then /setup create.'
                elif preference_note:
                    self.notice = preference_note
            elif command.name == 'copy':
                if args not in ((), ('reply',)):
                    raise ValueError('Use /copy or /copy reply')
                name = self.active()
                if args:
                    content = (self.current_response.get(name) or self.responses.get(name, '')) if name else ''
                else:
                    content = '\n'.join(self.lines[name] if name else self.system_lines)
                if not content:
                    raise ValueError('No displayed text to copy yet')
                from .clipboard import copy_text
                copy_text(safe_text(content))
                self.notice = 'Copied selected reply to clipboard.' if args else 'Copied displayed session text to clipboard (may include private details).'
            elif command.name in ("help", "?"):
                self.notice = "Commands: /agent new, /sessions, /resume, /providers, /doctor, /approve, /share, /cancel, /quit"
                active = self.active()
                help_text = (
                    "Commands:\n"
                    '/manual [TOPIC] (shipped documentation; PgUp/PgDn to read)\n'
                    '/image "PATH.png" QUESTION (send workspace PNG/JPEG to selected image-capable provider)\n'
                    '/image --compare "REFERENCE" "RESULT" -- QUESTION (2 to 4 images, in order)\n'
                    '/image --inspect "PATH" (local header check; no model call)\n'
                    '/image --list [DIRECTORY] (browse local PNG/JPEG files; no upload)\n'
                    "/new agent [PROVIDER] [NAME] | /setup (guided context, template, model and first task)\n"
                    "/agent new PROVIDER [NAME] [--model MODEL] [--terminal|--terminal-input] [--role ROLE] (direct start)\n"
                    "/agent new claude [NAME] --trust-workspace\n"
                    "/agent | /agent list | /agent select NAME\n"
                    "/agent permissions [ask|automatic|user-only] | /agent audit\n"
                    "/transport [python|rust [SERVICE_PATH]|environment] (new sessions only)\n"
                    "/art [status] | /art crystal \"PATH\" | /art default (this run)\n"
                    "/run [--timeout SECONDS --] EXECUTABLE [ARGUMENTS...] | /run-cancel\n"
                    "/role templates | /role template TEMPLATE | /role list | /role create NAME TEMPLATE | /role show NAME\n"
                    "/role set NAME FIELD VALUE | /role prepare NAME | /role review | /role apply | /role status | /role discard | /role remove NAME\n"
                    "/inbox | /back | /clear (activity, conversation, clear display)\n"
                    "/requests | /request ID (list or review pending requests)\n"
                    "/request-env ID (show command environment values, including possible secrets)\n"
                    "/agent close [NAME] (closes the named or selected live session)\n"
                    "/models | /model MODEL (list or change models where supported)\n"
                    "/copy [reply] (copy retained session display or latest reply to Windows clipboard)\n"
                    "/api (configure Free.ai or custom HTTPS chat/JSON workflows; Rust handles requests)\n"
                    "/tool | /workflow (grant agent helpers to API models; run bounded repeat-until-done tasks)\n"
                    "/app (native creative application helpers and detected capabilities)\n"
                    "/youtube setup | /youtube new NAME (channel connection and reviewed publishing)\n"
                    "/workspace (show current path) | /workspace \"PATH\" (switch after closing sessions)\n"
                    "/doctor (local setup checks; does not start providers)\n"
                    "/caffie [PROVIDER|forget|tools] (tools connects selected helper to live tools; /coffi also works)\n"
                    "/verify-report PATH (inspect imported startup report using Rust)\n"
                    "/verify start | /verify host | /verify list | /verify request CHECK | /verify status ID (reviewed startup handoff)\n"
                    "/providers | /provider add [--replace] NAME \"ABSOLUTE-PATH\" acp [ARGS...]\n"
                    "Provider arguments are saved locally; avoid secrets.\n"
                    "/provider add NAME \"ABSOLUTE-PATH\" codex|claude\n"
                    "/provider home NAME | /provider home NAME \"DIRECTORY\" | /provider home NAME --default\n"
                    "/provider remove NAME (remove explicit registration)\n"
                    "/save-session [--replace] | /sessions | /resume [NAME] [--terminal|--terminal-input] [--role ROLE] [--trust-workspace] | /forget-session NAME\n"
                    "/approve ID CHOICE | /choose ID NUMBER (ACP) | /cancel-approval ID | /cancel (turn)\n"
                    "/answer ID QUESTION_ID TEXT | /send-answers ID\n"
                    "/share SOURCE | /share-live SOURCE | /share-review | /send-share | /discard-share\n"
                    "/quit | //TEXT sends a literal slash command to the selected agent\n"
                    "Up/Down recalls slash commands; Ctrl+U clears the composer"
                )
                if active:
                    self.lines[active].append(help_text)
                else:
                    self.system_lines.append(help_text)
                self._scroll_to_entry_start(help_text, active)
            elif command.name == "art":
                if not args or (len(args) == 1 and args[0].casefold() == "status"):
                    self._show_list("Terminal art", [f"Source: {safe_text(self._pixel_source)}",
                        "Loading" if self._pixel_loading else ("Color renderer available" if self._pixel_available else "Using plain or ASCII layout"),
                        "/art crystal \"PATH\" | /art default (changes last for this run)"])
                elif len(args) == 2 and args[0].casefold() == "crystal":
                    self._start_pixel_load(Path(args[1]))
                    self.notice = "Loading custom crystal."
                elif len(args) == 1 and args[0].casefold() == "default":
                    self._start_pixel_load(None)
                    self.notice = "Loading built-in art."
                else:
                    raise ValueError('Use /art status, /art crystal "PATH", or /art default')
            elif command.name == "agent" and (not args or (len(args) == 1 and args[0].casefold() == "list")):
                self._show_list("Live sessions", [f"{name} ({self.manager.sessions[name].status})" for name in self.names()])
            elif command.name == "inbox" and not args:
                sessions = [f"{name} [{session.status}]" + (f" - {self.tasks[name]}" if name in self.tasks else "")
                            for name, session in self.manager.sessions.items()]
                self._show_list("Inbox", [*sessions, *reversed(self.activity)])
                self.inbox_view = True
                size = shutil.get_terminal_size((100, 30))
                width, height = max(40, size.columns), max(12, size.lines)
                _, _, available = self._layout(width, height)
                self.inbox_scroll = max(0, len(self._inbox_body(width)) - available)
                self.notice = "Activity trail: /back returns to the conversation."
            elif command.name == "back" and not args:
                self.inbox_view = False
                self.notice = "Conversation view."
            elif command.name == "clear" and not args:
                name = self.active()
                if name is None:
                    self.system_lines.clear()
                    self.system_scroll = 0
                else:
                    self.lines[name].clear()
                    self.scroll[name] = 0
                    self._anchor_row_cache.pop(name, None)
                self._wrap_cache_key = None
                self._wrap_cache.clear()
                self._wrapped_entries.clear()
                self.notice = "Display cleared; provider history and staged data remain."
            elif command.name == "role" and args:
                action = args[0].casefold()
                if action == "templates" and len(args) == 1:
                    templates = self._role_templates()
                    self._show_list("Role templates", [f"{key}: {value.get('title', '')} — {value.get('mission', '')}"
                                                       for key, value in templates.items() if isinstance(value, dict)])
                elif action == "template" and len(args) == 2:
                    template = self._role_templates().get(args[1].casefold())
                    fields = ("title", "mission", "behavior", "boundaries", "instructions", "recommended_mode")
                    if not isinstance(template, dict) or not all(isinstance(template.get(field), str) for field in fields):
                        raise ValueError("Unknown or invalid role template; use /role templates")
                    self._show_list("Role template", [f"{field}: {template[field]}" for field in fields] +
                                    ["Recommendation only; permissions do not change.",
                                     f"Preview only. To save this starter, enter /role create {args[1].casefold()} {args[1].casefold()}."])
                elif action in ("list",) and len(args) == 1:
                    self._role_action("list", ())
                    self.notice = "Loading workspace roles."
                elif action in ("show", "prepare", "remove") and len(args) == 2:
                    self._role_action(action, (args[1],))
                    self.notice = f"Role {action} requested."
                elif action == "create" and len(args) == 3:
                    self._role_action("create", (args[1], args[2]))
                    self.notice = "Creating workspace role."
                elif action == "set" and len(args) >= 4:
                    self._role_action("set", (args[1], args[2], " ".join(args[3:])))
                    self.notice = "Updating workspace role."
                elif action == "discard" and len(args) == 1:
                    draft = self._role_draft
                    if draft is None or self.active() != draft[0] or self.manager.sessions.get(draft[0]) is not draft[1]:
                        raise ValueError("Select the session with a staged role first")
                    self._role_draft = None
                    self.notice = "Staged role discarded."
                elif action == "review" and len(args) == 1:
                    draft = self._role_draft
                    if draft is None or self.active() != draft[0] or self.manager.sessions.get(draft[0]) is not draft[1]:
                        raise ValueError("Select the session with a staged role first")
                    name, _, role_name, content, recommendation = draft
                    self._append_review(name, [f"[Staged role: {safe_text(role_name)}; review below, then /role apply or /role discard]",
                                               content, f"[Recommended Cof-Ai command mode: {recommendation}; permissions unchanged]"])
                    self.notice = f"Review the staged role for {name}; no instructions sent."
                elif action == "status" and len(args) == 1:
                    name = self.active()
                    assignment = self._role_assignments.get(name) if name else None
                    if assignment is None or self.manager.sessions.get(name) is not assignment[0]:
                        raise ValueError("No role has been applied to the selected session")
                    self._command_settings(name, "get")
                    self.lines[name].append(f"[Last submitted role: {safe_text(assignment[1])}; recommended Cof-Ai command mode: {assignment[2]}; provider acceptance not confirmed]")
                    self.notice = "Loading this session's current command permission."
                elif action == "apply" and len(args) == 1:
                    draft = self._role_draft
                    if draft is None or self.active() != draft[0] or self.manager.sessions.get(draft[0]) is not draft[1]:
                        raise ValueError("Select the session with a staged role first")
                    name, session, role_name, content, recommendation = draft
                    self.manager.send(name, content)
                    # A successful local submission is not undone by later
                    # display/log errors. Never leave the role retryable then.
                    self._role_assignments[name] = (session, role_name, recommendation)
                    self._role_draft = None
                    self._finish_submission(name, f'Role instructions: {role_name}',
                        f'[Submitted reviewed role instructions: {safe_text(role_name)}; provider acceptance not yet confirmed]',
                        [('You (role instructions)', content)],
                        f'Role instructions submitted to {name}; command permissions unchanged.')
                else:
                    raise ValueError("Use /role templates, template, list, create, show, set, prepare, review, apply, status, discard or remove")
            elif command.name == "requests" and not args:
                entries = []
                for name, session in self.manager.sessions.items():
                    with session.lock:
                        for request_id, request in session.approvals.items():
                            kind = "question" if request.get("method") == "item/tool/requestUserInput" else "permission"
                            handle = self._request_handle(name, request_id, request)
                            entries.append(f"{handle} | {name} | {kind} | ID {_display_request_id(request_id)}")
                self._show_list("Pending requests (select a session to review)", entries)
            elif command.name == "request" and len(args) == 1:
                name = self.active()
                if name is None:
                    raise ValueError("Select a session first")
                session = self.manager.sessions[name]
                with session.lock:
                    request_id, request = self._resolve_request(name, args[0])
                    if request.get("method") == "_kiro/terminal/write":
                        preview = request.get("_cofai_input_preview")
                        if not isinstance(preview, dict):
                            raise ValueError("Terminal input review is unavailable")
                    else:
                        preview = request.get("_cofai_command_preview", request.get("params", {}))
                    rendered = json.dumps(preview, ensure_ascii=False)
                    choices = self._approval_choices(request)
                prefix = ("Cof-Ai choices: " if request.get("method") in ("terminal/create", "_kiro/terminal/write") else
                          "Claude choices: " if request.get("method") == "cofai/claude_permission" else
                          "ACP options: " if request.get("method") == "session/request_permission" else "Codex choices: ")
                if request.get("method") == "session/request_permission" and choices:
                    entries = [rendered, prefix.rstrip(), *choices]
                else:
                    entries = [rendered] + ([prefix + ", ".join(choices)] if choices else [])
                staged = self.answers.get((name, str(request_id))) if self._answer_requests.get((name, str(request_id))) is request else None
                if request.get("method") == "item/tool/requestUserInput" and staged:
                    entries.append("Staged answers (not yet sent): " + json.dumps(staged, ensure_ascii=False))
                self._show_list(f"Pending request {_display_request_id(request_id)}", entries)
                from .review_panel import ReviewPanel
                self._review_panel = ReviewPanel(self, name, request_id, request)
            elif command.name == "request-env" and len(args) == 1:
                name = self.active()
                if name is None:
                    raise ValueError("Select a session first")
                session = self.manager.sessions[name]
                with session.lock:
                    request_id, request = self._resolve_request(name, args[0])
                    if request.get("method") != "terminal/create":
                        raise ValueError("This request is not a Cof-Ai terminal command")
                    values = request.get("_cofai_command_environment", ())
                    if not isinstance(values, tuple):
                        raise ValueError("Command environment is unavailable")
                    rendered = json.dumps([{"name": key, "value": value} for key, value in values], ensure_ascii=False)
                self._show_list(f"Command environment {_display_request_id(request_id)} (may contain secrets)", [rendered])
            elif command.name == "agent" and len(args) == 2 and args[0].casefold() == "select":
                matches = [name for name in self.names() if name.casefold() == args[1].casefold()]
                if not matches:
                    raise ValueError("Session not found; use /agent list")
                self.select_session(self.names().index(matches[0]))
                self.notice = f"Selected {matches[0]}."
            elif command.name == "agent" and len(args) in (1, 2) and args[0].casefold() == "close":
                previous = self.active()
                name = (next((n for n in self.names() if n.casefold() == args[1].casefold()), None)
                        if len(args) == 2 else previous)
                if name is None:
                    raise ValueError("Session not found; use /agent list" if len(args) == 2 else "Select a session first")
                if previous is not None:
                    self._drafts[previous] = self.draft
                session = self.manager.sessions[name]
                cleanup_errors = []
                run_entry = self._user_runs.pop(name, None)
                if run_entry is not None and run_entry[0] is session:
                    try:
                        run_entry[1].close()
                    except Exception as error:
                        cleanup_errors.append(safe_text(str(error)))
                self._finish_conversation(name, session)
                try:
                    self.manager.close_session(name)
                except Exception as error:
                    # The manager already removed and invalidated the session.
                    # Finish local cleanup even when provider exit is uncertain.
                    cleanup_errors.append(safe_text(str(error)))
                if previous in self.manager.sessions:
                    self.selected = self.names().index(previous)
                log = self._conversations.pop(name, None)
                if log is not None:
                    self._queue_log(name, log, force=True)
                    if log.token is not None and not log.loading:
                        self._conversation_writer.release(log.token)
                        log.entries.clear()
                        log._bytes = 0
                self._drafts.pop(name, None)
                self._command_history.pop(name, None)
                self._history_navigation.pop(name, None)
                target = self.active()
                self.draft = self._drafts.get(target, "") if target is not None else ""
                self._command_pending.pop(name, None)
                self._schedule_backend_disposal(name, session)
                self.lines.pop(name, None)
                self.responses.pop(name, None)
                self.current_response.pop(name, None)
                self.current_truncated.discard(name)
                self._response_pending_cr.discard(name)
                self._replay_pending_cr.pop(name, None)
                self._anchor_row_cache.pop(name, None)
                self.response_truncated.discard(name)
                self.scroll.pop(name, None)
                self.session_providers.pop(name, None)
                self.session_transports.pop(name, None)
                self.unread.discard(name)
                self.tasks.pop(name, None)
                self.answers = {key: value for key, value in self.answers.items() if key[0] != name}
                self._answer_requests = {key: value for key, value in self._answer_requests.items() if key[0] != name}
                self._request_handles = {handle: item for handle, item in self._request_handles.items() if item[0] != name}
                if self.share_draft and name in self.share_draft[:2]:
                    self.share_draft = None
                if self._role_draft and self._role_draft[0] == name:
                    self._role_draft = None
                self._role_assignments.pop(name, None)
                getattr(self._tools, 'caffie_sessions', {}).pop(name, None)
                self._new_agent_models.pop(name, None)
                if self._agent_setup is not None and self._agent_setup.session is session:
                    self._agent_setup = None
                self.notice = f"Closed {name}. Saved session metadata was not removed."
                if cleanup_errors:
                    self.notice = f'Removed {name}; cleanup failed: ' + '; '.join(cleanup_errors) + '. Process exit is not confirmed.'
            elif command.name == "agent" and len(args) in (1, 2) and args[0].casefold() == "permissions":
                name = self.active()
                if name is None:
                    raise ValueError("Select a session first")
                if len(args) == 1:
                    self._command_settings(name, "get")
                else:
                    mode = args[1].casefold()
                    if mode not in ("ask", "automatic", "user-only"):
                        raise ValueError("Use /agent permissions ask|automatic|user-only")
                    self._command_settings(name, "set", mode)
                self.notice = "Loading Cof-Ai command permissions."
            elif command.name == "agent" and len(args) == 1 and args[0].casefold() == "audit":
                name = self.active()
                if name is None:
                    raise ValueError("Select a session first")
                self._command_settings(name, "audit")
                self.notice = "Loading Cof-Ai command audit."
            elif command.name == "run" and args:
                name = self.active()
                if name is None:
                    raise ValueError("Select a session first")
                self._start_user_command(name, args)
                self.notice = "User command submitted. Use /run-cancel to request cancellation."
            elif command.name == "run-cancel" and not args:
                name = self.active()
                entry = self._user_runs.get(name) if name is not None else None
                if entry is None or self.manager.sessions.get(name) is not entry[0]:
                    raise ValueError("No user command is active in the selected session")
                entry[1].cancel()
                self.notice = "User command cancellation requested; waiting for the observed outcome."
            elif command.name == "agent" and len(args) == 1 and args[0].casefold() == "new":
                providers = load_providers()
                entries = ["Choose with /agent new PROVIDER [NAME].", "No provider starts until you choose one."]
                for provider in sorted(providers.values(), key=lambda item: item.name.casefold()):
                    executable = Path(provider.executable)
                    state = ("missing file" if not executable.is_file() else "unsupported batch file" if
                             executable.suffix.lower() in (".bat", ".cmd") else "file found")
                    entries.append(f"{provider.name} ({provider.protocol}): {state}")
                if not providers:
                    entries.append("None found. Use /providers or /provider add.")
                entries.append("File detection does not verify login or compatibility.")
                self.inbox_view = False
                self._show_list("Choose a provider", entries)
            elif command.name == "agent" and len(args) >= 2 and args[0].casefold() == "new":
                remaining = list(args[2:])
                # Validate adjacent values before removing standalone flags;
                # otherwise a flag after --model/--role can be silently skipped.
                for index, token in enumerate(remaining):
                    if token in ("--model", "--role", "--tools") and (index + 1 == len(remaining) or
                            not remaining[index + 1] or remaining[index + 1].startswith("--")):
                        raise ValueError(f"Use {token} { {'--model': 'MODEL', '--role': 'ROLE', '--tools': 'TOOL1,TOOL2'}[token]} once")
                if remaining.count("--terminal-input") > 1:
                    raise ValueError("Use --terminal-input at most once")
                terminal_input = "--terminal-input" in remaining
                if terminal_input:
                    remaining.remove("--terminal-input")
                if remaining.count("--terminal") > 1:
                    raise ValueError("Use --terminal at most once")
                terminal_enabled = "--terminal" in remaining
                if terminal_enabled:
                    remaining.remove("--terminal")
                terminal_enabled = terminal_enabled or terminal_input
                if remaining.count("--trust-workspace") > 1:
                    raise ValueError("Use --trust-workspace at most once")
                trust_workspace = "--trust-workspace" in remaining
                if trust_workspace:
                    remaining.remove("--trust-workspace")
                model = None
                if "--model" in remaining:
                    index = remaining.index("--model")
                    if index + 1 >= len(remaining) or remaining.count("--model") != 1 or remaining[index + 1].startswith("--"):
                        raise ValueError("Use --model MODEL once")
                    model = remaining[index + 1]
                    del remaining[index:index + 2]
                tool_names = None
                if '--tools' in remaining:
                    index = remaining.index('--tools')
                    if remaining.count('--tools') != 1 or index + 1 >= len(remaining) or remaining[index + 1].startswith('--'):
                        raise ValueError('Use --tools TOOL1,TOOL2 once')
                    tool_names = remaining[index + 1].split(',')
                    del remaining[index:index + 2]
                role_name = None
                if "--role" in remaining:
                    index = remaining.index("--role")
                    if index + 1 >= len(remaining) or remaining.count("--role") != 1 or remaining[index + 1].startswith("--"):
                        raise ValueError("Use --role ROLE once")
                    if self._role_pending is not None:
                        raise ValueError("Wait for the current role operation to finish")
                    if self._role_draft is not None:
                        raise ValueError("A role is already staged; apply or discard it before starting another agent with --role")
                    role_name = remaining[index + 1]
                    del remaining[index:index + 2]
                if len(remaining) > 1 or (remaining and remaining[0].startswith("--")):
                    raise ValueError("Use /agent new PROVIDER [NAME] [--model MODEL]")
                selected_transport = (self._provider_transport, self._provider_service)
                def start_agent() -> None:
                    transport_option = {"provider_transport": selected_transport} if role_name is not None else {}
                    if tool_names is not None:
                        transport_option['agent_tools'] = tool_names
                    if terminal_input:
                        self.add(args[1], remaining[0] if remaining else args[1], model=model,
                                 trust_workspace=trust_workspace, terminal_enabled=True, terminal_input=True, **transport_option)
                    elif terminal_enabled:
                        self.add(args[1], remaining[0] if remaining else args[1], model=model,
                                 trust_workspace=trust_workspace, terminal_enabled=True, **transport_option)
                    elif trust_workspace:
                        self.add(args[1], remaining[0] if remaining else args[1], model=model, trust_workspace=True, **transport_option)
                    else:
                        self.add(args[1], remaining[0] if remaining else args[1], model=model, **transport_option)
                    agent_name = remaining[0] if remaining else args[1]
                    session = self.manager.sessions.get(agent_name)
                    if model is None and session is not None:
                        self._new_agent_models[agent_name] = session
                        self.notice = "Connecting; provider models will appear when ready. No prompt sent."
                    if role_name is not None:
                        self._role_action("prepare", (role_name,))
                if role_name is None:
                    start_agent()
                else:
                    self._role_action("preflight", (role_name,), after_lookup=start_agent)
                    self.notice = "Checking role before starting the agent."
            elif command.name == "transport" and not args:
                effective = ("rust (experimental)" if self._provider_transport == "rust" or
                             (self._provider_transport == "environment" and os.environ.get("COFAI_EXPERIMENTAL_RUST_PROVIDER_SERVICE")) else "python")
                entries = [f"Selection: {self._provider_transport}; effective for new sessions: {effective}",
                           "Existing sessions and permission settings do not change."]
                entries.extend(f"{name}: {self.session_transports[name]}" for name in self.names()
                               if name in self.session_transports)
                entries.append("/transport python | /transport rust [SERVICE_PATH] | /transport environment")
                self._show_list("Provider transport", entries)
            elif command.name == "transport" and args:
                mode = args[0].casefold()
                if mode == "rust" and len(args) in (1, 2):
                    candidate = (Path(args[1]).expanduser() if len(args) == 2 else
                        native_binary("cofai-provider-service"))
                    if not candidate.is_absolute():
                        candidate = self.workspace / candidate
                    candidate = candidate.resolve(strict=True)
                    if not candidate.is_file():
                        raise ValueError("Rust provider service must be a file")
                    self._provider_transport, self._provider_service = "rust", candidate
                elif mode in ("python", "environment") and len(args) == 1:
                    self._provider_transport, self._provider_service = mode, None
                else:
                    raise ValueError("Use /transport python, /transport rust [SERVICE_PATH], or /transport environment")
                self.notice = f"Provider transport set to {mode} for new sessions; existing sessions unchanged."
            elif command.name == 'verify':
                from .verification_handoff import command as verification_command
                verification_command(self, args)
            elif command.name == 'verify-report' and len(args) == 1:
                path = Path(args[0]).expanduser()
                self._inspect_verification(path if path.is_absolute() else self.workspace / path)
                self.notice = 'Inspecting startup report; no provider will be launched.'
            elif command.name == "doctor" and not args:
                try:
                    providers = load_providers()
                    providers_error = None
                except (ValueError, CompanionError) as exc:
                    providers, providers_error = {}, str(exc)
                try:
                    homes = load_provider_homes()
                    homes_error = None
                except CompanionError as exc:
                    homes, homes_error = {}, str(exc)
                effective = ("rust (experimental)" if self._provider_transport == "rust" or
                             (self._provider_transport == "environment" and os.environ.get("COFAI_EXPERIMENTAL_RUST_PROVIDER_SERVICE")) else "python")
                backend = self._command_backend_executable
                entries = [f"Workspace: {self.workspace}",
                           f"Provider transport for new sessions: {effective} (/transport for details)"]
                if effective.startswith("rust"):
                    service = (self._provider_service if self._provider_transport == "rust" else
                               os.environ.get("COFAI_EXPERIMENTAL_RUST_PROVIDER_SERVICE"))
                    try:
                        service_found = bool(service) and Path(service).resolve(strict=True).is_file()
                    except (OSError, ValueError):
                        service_found = False
                    entries.append("Rust provider service file found; runtime not checked" if service_found else
                                   "Rust provider service file missing or invalid; use /transport to change it")
                entries.extend([
                           ("Rust command backend file found; runtime not checked" if backend.is_file() else
                            "Rust command backend file missing; see build instructions in the manual"),
                           "Provider files (detection does not verify startup, login or model access):"])
                for provider in sorted(providers.values(), key=lambda item: item.name.casefold()):
                    executable = Path(provider.executable)
                    state = ("missing" if not executable.is_file() else "unsupported batch launcher" if
                             executable.suffix.lower() in (".bat", ".cmd") else "file found")
                    entries.append(f"  {provider.name} ({provider.protocol}): {state}")
                if providers_error:
                    entries.append(f"Provider configuration could not be read: {providers_error}")
                elif not providers:
                    entries.append("  None found; use /providers or /provider add")
                if homes_error:
                    entries.append(f"Provider home settings could not be read: {homes_error}")
                else:
                    for provider in sorted(providers.values(), key=lambda item: item.name.casefold()):
                        home = homes.get(provider.name)
                        if home and not Path(home).is_dir():
                            entries.append(f"{provider.name}: configured home directory is missing; use /provider home {provider.name}.")
                has_kiro = any(provider.builtin_kiro for provider in providers.values())
                has_codex = any(provider.protocol == 'codex' for provider in providers.values())
                if has_kiro or has_codex:
                    profile_status, profile_hresult = windows_profile_lookup()
                    if profile_status == "unavailable":
                        entries.append(f"Windows profile lookup failed (0x{profile_hresult:08X}); provider startup may be affected. A provider home override does not repair the Windows profile lookup.")
                        if has_kiro:
                            entries.append('Check startup in your normal Windows terminal: python scripts/probe-kiro-startup.py --engine v1')
                        if has_codex:
                            for provider in providers.values():
                                if provider.protocol == 'codex':
                                    entries.append(f'Check startup in your normal Windows terminal: python scripts/probe-codex-startup.py --provider {provider.name}')
                entries.append("No provider was started and no model prompt was sent.")
                self._show_list("Local setup", entries)
            elif command.name == "providers" and not args:
                entries = ["Provider arguments are saved locally; avoid secrets."]
                configured = load_providers()
                homes = load_provider_homes()
                for p in configured.values():
                    path = Path(p.executable)
                    issue = " [file missing]" if not path.is_file() else (
                        " [batch launcher unsupported; register an executable]" if path.suffix.lower() in (".bat", ".cmd") else "")
                    entries.append(f"{p.name} ({p.protocol}) - {p.executable}{issue}")
                    if p.name in homes:
                        home_issue = " [directory missing]" if not Path(homes[p.name]).is_dir() else ""
                        entries.append(f"  {p.name} home: {homes[p.name]}{home_issue}")
                for detected in detected_clis():
                    if detected["available"] and detected["name"] not in configured:
                        entries.append(f"{detected['name']} - {detected['path']} [detected only; protocol compatibility not checked]")
                self._show_list("Providers", entries)
            elif command.name == "workspace" and not args:
                self._show_list("Current workspace", [str(self.workspace)])
            elif command.name == "workspace" and len(args) == 1:
                if self.names():
                    raise ValueError("Close all live sessions before switching workspace")
                if self._role_pending is not None:
                    raise ValueError("Wait for the role operation to finish before switching workspace")
                candidate = Path(args[0]).expanduser().resolve(strict=True)
                if not candidate.is_dir():
                    raise ValueError("Workspace must be an existing directory")
                self.workspace = candidate
                with self._role_backend_lock:
                    old_role_backend, self._role_backend = self._role_backend, None
                if old_role_backend is not None:
                    threading.Thread(target=old_role_backend.close, daemon=True, name="cofai-role-backend-close").start()
                self.store = SessionStore(candidate)
                self.share_draft = None
                self._role_draft = None
                self._role_assignments.clear()
                self.session_transports.clear()
                self.answers.clear()
                self._answer_requests.clear()
                self._request_handles.clear()
                self.tasks.clear()
                self.activity.clear()
                self.system_lines.clear()
                self.system_scroll = 0
                self._drafts.clear()
                self._command_history.clear()
                self._history_navigation.clear()
                self.draft = ""
                self.notice = f"Workspace changed to {candidate}. No agents were started."
            elif command.name == "provider" and len(args) >= 4 and args[0].casefold() == "add":
                replace = args[1] == "--replace"
                fields = args[2:] if replace else args[1:]
                if len(fields) < 3:
                    raise ValueError("Use /provider add [--replace] NAME PATH PROTOCOL [ARGS...]")
                p = save_provider(fields[0], fields[1], fields[2].casefold(), fields[3:], replace=replace)
                self.notice = f"Saved provider {p.name} ({p.protocol})."
            elif command.name == "provider" and len(args) == 2 and args[0].casefold() == "home":
                name = args[1].casefold()
                provider = load_providers().get(name)
                if provider is None:
                    raise ValueError("Provider not found; use /providers first")
                current = load_provider_homes().get(name)
                entries = [current or "No Cof-Ai override; provider inherits the terminal environment", provider_home_description(provider),
                           f'/provider home {name} "ABSOLUTE-DIRECTORY"', f"/provider home {name} --default"]
                if provider.builtin_kiro:
                    profile_status, profile_hresult = windows_profile_lookup()
                    if profile_status == "unavailable":
                        entries.append(f"Windows profile folder lookup failed (0x{profile_hresult:08X}); this may affect Kiro even with KIRO_HOME set.")
                self._show_list(f"Provider home for {name}", entries)
            elif command.name == "provider" and len(args) == 3 and args[0].casefold() == "home":
                name = args[1].casefold()
                if name not in load_providers():
                    raise ValueError("Provider not found; use /providers first")
                if args[2] == "--default":
                    set_provider_home(name, None)
                    self.notice = f"{name} will inherit the terminal environment on new sessions."
                else:
                    set_provider_home(name, args[2])
                    self.notice = f"Saved {name} home for new sessions; provider authentication may differ."
            elif command.name == "provider" and len(args) == 2 and args[0].casefold() == "remove":
                if not remove_provider(args[1]):
                    raise ValueError("No explicit provider registration found for that name")
                self.notice = "Registration removed. Automatically detected providers may still appear."
            elif command.name == "save-session" and (not args or args == ("--replace",)):
                name = self.active()
                if name is None or not self.manager.sessions[name].session_id:
                    raise ValueError("Select a started session to save")
                session = self.manager.sessions[name]
                if getattr(session.adapter, 'supports_resume', True) is False:
                    raise ValueError('Application helpers do not have remote sessions to resume; created files remain in the workspace')
                if getattr(session, 'provider', None) == 'api':
                    raise ValueError('API chat has no remote session to restore; use /copy to retain its displayed conversation')
                if getattr(session, "provider", None) == "claude" and not session.adapter.session_confirmed:
                    raise ValueError("Claude has not confirmed this session ID yet")
                if args:
                    self.store.save(name, self.session_providers[name], self.manager.sessions[name].session_id, replace=True)
                else:
                    self.store.save(name, self.session_providers[name], self.manager.sessions[name].session_id)
                self.notice = f"Saved session {name}. Use /sessions to list saved sessions."
                try:
                    self._enable_log(name)
                    self.notice = f'Saved session {name}. Local plaintext conversation log queued; updates will be saved.'
                except (OSError, ValueError, RuntimeError, AttributeError) as exc:
                    self.notice = f'Saved session {name}; local conversation log unavailable: {safe_text(str(exc))}'
            elif command.name in {"sessions", "resume"} and not args:
                records = self.store.list()
                self._show_list("Continue a session", [
                    *[f'{name} [open: {self.manager.sessions[name].status}]' for name in self.names()],
                    *[f'{r.name} ({r.provider}) [saved]' for r in records],
                    'Use /resume NAME to continue. Quote names containing spaces.',
                    'Completed provider sessions are remembered automatically; /save-session also enables local conversation logging.',
                    'API chats and native app helpers have no remote history to restore.'])
            elif command.name == "forget-session" and len(args) == 1:
                records = [r for r in self.store.list() if r.name.casefold() == args[0].casefold()]
                if not self.store.remove(args[0]):
                    raise ValueError("Saved session not found; use /sessions")
                self.notice = "Saved session entry removed. Local log deletion queued; provider history is unchanged."
                if records:
                    record = records[0]
                    self._remembered_completions.add((str(self.store.path), record.provider, record.session_id))
                    identity = (record.provider, record.session_id)
                    matches = [(name, log) for name, log in self._conversations.items() if log.identity == identity]
                    if matches:
                        name, log = matches[0]
                        token = log.token or object()
                        log.token = None
                    else:
                        name, token = record.name, object()
                        log = Conversation(None)
                        log.root = self.store.path.parent
                        log.identity = identity
                    self._conversation_tokens[token] = (name, log)
                    if self._conversation_writer is None:
                        self._conversation_writer = ConversationWriter(self._command_backend_executable)
                    self._conversation_writer.submit('remove', token, log.root, identity)
            elif command.name == "resume" and args:
                live = next((name for name in self.names() if name.casefold() == args[0].casefold()), None)
                if live is not None:
                    if len(args) != 1:
                        raise ValueError('Session is already open; select it with /resume NAME. Startup flags require closing it first.')
                    if self.manager.sessions[live].status in {'error', 'disconnected', 'closed'}:
                        raise ValueError('Close the disconnected session with /agent close NAME, then /resume NAME to restore its saved provider history')
                    self.select_session(self.names().index(live))
                    self.notice = f'Selected {live}. Continue when ready; no prompt was sent.'
                    return True
                remaining = list(args[1:])
                for index, token in enumerate(remaining):
                    if token == "--role" and (index + 1 == len(remaining) or
                            not remaining[index + 1] or remaining[index + 1].startswith("--")):
                        raise ValueError("Use --role ROLE once")
                if remaining.count("--terminal") > 1 or remaining.count("--terminal-input") > 1 or remaining.count("--trust-workspace") > 1:
                    raise ValueError("Use each resume flag at most once")
                terminal_input = "--terminal-input" in remaining
                if terminal_input:
                    remaining.remove("--terminal-input")
                terminal_enabled = "--terminal" in remaining
                trust_workspace = "--trust-workspace" in remaining
                if terminal_enabled:
                    remaining.remove("--terminal")
                terminal_enabled = terminal_enabled or terminal_input
                if trust_workspace:
                    remaining.remove("--trust-workspace")
                role_name = None
                if "--role" in remaining:
                    index = remaining.index("--role")
                    if index + 1 >= len(remaining) or remaining.count("--role") != 1 or remaining[index + 1].startswith("--"):
                        raise ValueError("Use --role ROLE once")
                    if self._role_pending is not None:
                        raise ValueError("Wait for the current role operation to finish")
                    if self._role_draft is not None:
                        raise ValueError("A role is already staged; apply or discard it before resuming another agent with --role")
                    role_name = remaining[index + 1]
                    del remaining[index:index + 2]
                if remaining:
                    raise ValueError("Use /resume NAME [--terminal] [--role ROLE] [--trust-workspace]")
                records = [r for r in self.store.list() if r.name.casefold() == args[0].casefold()]
                if len(records) != 1:
                    raise ValueError("Saved session not found; use /sessions")
                record = records[0]
                options = {"resume_id": record.session_id}
                if trust_workspace:
                    options["trust_workspace"] = True
                if terminal_enabled:
                    options["terminal_enabled"] = True
                if terminal_input:
                    options["terminal_input"] = True
                selected_transport = (self._provider_transport, self._provider_service)
                def resume_agent() -> None:
                    transport_option = {"provider_transport": selected_transport} if role_name is not None else {}
                    self.add(record.provider, record.name, **options, **transport_option)
                    if record.name in self.manager.sessions:
                        try:
                            self._enable_log(record.name, load=True, identity=(record.provider, record.session_id))
                        except Exception as error:
                            self.notice = ('Provider resume started; local history unavailable: ' + safe_text(str(error))
                                           + '. Provider connection status is separate.')
                            self.lines[record.name].append('[' + self.notice + ']')
                    if role_name is not None:
                        self._role_action("prepare", (role_name,))
                if role_name is None:
                    resume_agent()
                else:
                    self._role_action("preflight", (role_name,), after_lookup=resume_agent)
                    self.notice = "Checking role before resuming the agent."
            elif command.name == "choose" and len(args) == 2:
                name = self.active()
                if name is None:
                    raise ValueError("Select a session first")
                request_id, request = self._resolve_request(name, args[0])
                ids = self._acp_option_ids(request)
                if not ids:
                    raise ValueError("Select a pending ACP permission request with valid options")
                if not args[1].isascii() or not args[1].isdecimal() or len(args[1]) > 2:
                    raise ValueError("Use /choose REQUEST NUMBER with an offered option number")
                index = int(args[1])
                if not 1 <= index <= len(ids):
                    raise ValueError("Option number is not offered for this request")
                self.manager.respond_permission(name, request_id, ids[index - 1], expected_request=request)
                self.notice = f"Choice sent to {safe_text(name)}."
            elif command.name == "approve" and len(args) == 2:
                name = self.active()
                if name is None:
                    raise ValueError("Select a session first")
                request_id, request = self._resolve_request(name, args[0])
                if request.get("method") in ("terminal/create", "_kiro/terminal/write"):
                    choice = args[1].casefold()
                    if choice not in ("allow", "deny"):
                        raise ValueError("Choose allow or deny for a Cof-Ai command")
                    session = self.manager.sessions[name]
                    with session.lock:
                        if session.approvals.get(request_id) is not request or session.terminal_coordinator is None:
                            raise ValueError("Terminal request is no longer pending")
                        session.terminal_coordinator.decide(request, allow=choice == "allow")
                        del session.approvals[request_id]
                    self.notice = "Cof-Ai decision submitted; awaiting backend confirmation."
                else:
                    self.manager.respond_permission(name, request_id, args[1], expected_request=request)
                    self.notice = f"Choice sent to {safe_text(name)}."
            elif command.name == "cancel-approval" and len(args) == 1:
                name = self.active()
                if name is None:
                    raise ValueError("Select a session first")
                session = self.manager.sessions[name]
                request_id, request = self._resolve_request(name, args[0])
                if request.get("method") in ("terminal/create", "_kiro/terminal/write"):
                    with session.lock:
                        if session.approvals.get(request_id) is not request or session.terminal_coordinator is None:
                            raise ValueError("Terminal request is no longer pending")
                        session.terminal_coordinator.decide(request, allow=False)
                        del session.approvals[request_id]
                    self.notice = "Command denial submitted; awaiting backend confirmation."
                else:
                    choice = None if session.provider == "kiro" else ("deny" if session.provider == "claude" else "cancel")
                    self.manager.respond_permission(name, request_id, choice, expected_request=request)
                    self.notice = f"Permission response sent to {safe_text(name)}."
            elif command.name == "answer" and len(args) >= 3:
                name = self.active()
                if name is None:
                    raise ValueError("Select a session first")
                request_id, request = self._resolve_request(name, args[0])
                questions = request.get("params", {}).get("questions", [])
                if request.get("method") != "item/tool/requestUserInput" or args[1] not in [q.get("id") for q in questions]:
                    raise ValueError("Question ID was not offered in this request")
                answer_key = (name, str(request_id))
                if self._answer_requests.get(answer_key) is not request:
                    self.answers[answer_key] = {}
                    self._answer_requests[answer_key] = request
                self.answers[answer_key][args[1]] = " ".join(args[2:])
                self.notice = "Answer staged. Use /send-answers ID after answering all questions."
            elif command.name == "send-answers" and len(args) == 1:
                name = self.active()
                if name is None:
                    raise ValueError("Select a session first")
                request_id, request = self._resolve_request(name, args[0])
                answer_key = (name, str(request_id))
                if self._answer_requests.get(answer_key) is not request:
                    raise ValueError("No answers staged for this request")
                staged = self.answers.get(answer_key, {})
                self.manager.respond_input(name, request_id, staged, expected_request=request)
                self.answers.pop(answer_key, None)
                self._answer_requests.pop(answer_key, None)
                self.notice = f"Answers sent to {safe_text(name)}."
            elif command.name == "cancel" and not args:
                name = self.active()
                if name is None:
                    raise ValueError("Select a session first")
                self.manager.cancel(name)
                self.notice = "Cancellation requested."
            elif command.name == "model" and len(args) == 1:
                name = self.active()
                if name is None:
                    raise ValueError("Select a session first")
                pending = self.manager.set_model(name, args[0])
                self.notice = ("Model change requested; waiting for provider confirmation." if pending else
                               f"Selected {args[0]} for the next turn; the provider will validate it.")
            elif command.name == "models" and not args:
                name = self.active()
                if name is None:
                    raise ValueError("Select a session first")
                self.manager.list_models(name)
                self.notice = "Loading model information for the selected session."
            elif command.name == "share" and len(args) == 1:
                if self.share_draft is not None:
                    raise ValueError("A share is already staged; use /share-review, /send-share or /discard-share first")
                target = self.active()
                matches = [name for name in self.names() if name.casefold() == args[0].casefold()]
                source = matches[0] if len(matches) == 1 else None
                if target is None or source not in self.responses or source == target:
                    raise ValueError("Select a target, then use /share SOURCE for another session")
                content = self.responses[source]
                if not content.strip():
                    raise ValueError("The source has no completed agent response to share")
                if source in self.response_truncated:
                    content = "[Earlier response text omitted; this is the last 100,000 characters.]\n\n" + content
                self.share_draft = (source, target, content)
                self._append_review(target, [f"[Proposed share from {source}; review below, then /send-share or /discard-share]", content])
                self.notice = f"Review the staged response from {source}; /send-share sends it only to {target}."
            elif command.name == "share-live" and len(args) == 1:
                if self.share_draft is not None:
                    raise ValueError("A share is already staged; use /share-review, /send-share or /discard-share first")
                target = self.active()
                matches = [name for name in self.names() if name.casefold() == args[0].casefold()]
                source = matches[0] if len(matches) == 1 else None
                source_session = self.manager.sessions.get(source)
                if target is None or source_session is None or source == target:
                    raise ValueError("Select a target, then use /share-live SOURCE for another session")
                if not getattr(source_session, "busy", False) or source_session.status != "running":
                    raise ValueError("The source is not currently producing a response")
                content = self.current_response.get(source, "")
                if not content.strip():
                    raise ValueError("The source has not produced response text yet")
                label = "[Partial response snapshot captured while the source was working; it may be incomplete.]"
                if source in self.current_truncated:
                    label += "\n[Earlier response text omitted; this is the last 100,000 characters.]"
                content = label + "\n\n" + content
                self.share_draft = (source, target, content)
                self._append_review(target, [f"[Proposed partial snapshot from {source}; frozen for review, then /send-share or /discard-share]", content])
                self.notice = f"Review the partial snapshot from {source}; it will not update automatically."
            elif command.name == "share-review" and not args:
                if self.share_draft is None or self.active() != self.share_draft[1]:
                    raise ValueError("Select the staged target to review its share")
                source, target, content = self.share_draft
                self._append_review(target, [f"[Staged share from {source}; review below, then /send-share or /discard-share]", content])
                self.notice = f"Review the staged response from {source}; /send-share sends it only to {target}."
            elif command.name == "send-share" and not args:
                if self.share_draft is None or self.active() != self.share_draft[1]:
                    raise ValueError("Select the staged target before sending, or stage with /share SOURCE")
                source, target, content = self.share_draft
                if not self.manager.sessions[target].events.empty():
                    raise ValueError("Still displaying earlier session activity; please send again shortly")
                self.manager.send(target, f"Context explicitly shared from session {source}:\n\n{content}")
                self.share_draft = None
                self._finish_submission(target, f'Shared response from {source}',
                    f'[Submitted the reviewed response from {source}; provider acceptance not yet confirmed]',
                    [('You (shared context)', content)], f'Share submitted to {target}.')
            elif command.name == "discard-share" and not args:
                if self.share_draft is None or self.active() != self.share_draft[1]:
                    raise ValueError("Select the staged target to discard its share")
                self.share_draft = None
                self.notice = "Staged share discarded."
            elif command.name in ("quit", "exit") and not args:
                raise EOFError
            else:
                raise ValueError("Unknown command or arguments; use /help")
            return True
        except (ValueError, OSError, RuntimeError, KeyError, CompanionError) as error:
            self.notice = safe_text(error)
            return False

    def _show_list(self, title: str, entries: list[str]) -> None:
        name = self.active()
        destination = self.lines[name] if name else self.system_lines
        text = title + ":\n" + ("\n".join(safe_text(entry) for entry in entries) if entries else "(none)")
        destination.append(text)
        self._scroll_to_entry_start(text, name)
        self.notice = f"{title}: {len(entries)}"

    def _append_review(self, name: str, entries: list[str]) -> None:
        self.lines[name].extend(entries)
        self._scroll_to_entry_start("\n".join(entries), name)

    def _scroll_to_entry_start(self, text: str, name: str | None) -> None:
        """Show the start of a new entry; Page Down reaches its remaining text."""
        size = shutil.get_terminal_size((100, 30))
        width, height = max(40, size.columns), max(12, size.lines)
        _, gutter, available = self._layout(width, height)
        line_width = width - len(gutter) - 1
        line_count = sum(len(_wrap_cells(line, line_width)) for line in safe_text(text).split("\n"))
        offset = max(0, line_count - available)
        if name:
            self.scroll[name] = offset
            if offset == 0:
                self._anchor_row_cache.pop(name, None)
        else:
            self.system_scroll = offset

    @staticmethod
    def _entry_rows(entry: str, width: int) -> int:
        return sum(len(_wrap_cells(line, width)) for line in safe_text(entry).split("\n"))

    def _anchor_counts(self, name: str, entries: list[str], width: int) -> list[int]:
        previous_width, previous = self._anchor_row_cache.get(name, (width, {}))
        if previous_width != width:
            previous = {}
        # Reuse the existing display wrapping for the selected session when
        # available, rather than wrapping a long visible history a second time.
        cache_key = self._wrap_cache_key
        if not previous and cache_key is not None and cache_key[:2] == (name, width + 1):
            previous = {id(entry): (entry, len(rows)) for entry, rows in zip(cache_key[2], self._wrapped_entries)}
        current = {}
        counts = []
        for entry in entries:
            cached = previous.get(id(entry))
            count = cached[1] if cached is not None and cached[0] is entry else self._entry_rows(entry, width)
            current[id(entry)] = (entry, count)
            counts.append(count)
        self._anchor_row_cache[name] = (width, current)
        return counts

    def _capture_scroll_anchors(self, ready: set[str]) -> dict:
        size = shutil.get_terminal_size((100, 30))
        width, height = max(40, size.columns), max(12, size.lines)
        _, gutter, available = self._layout(width, height)
        line_width = width - len(gutter) - 1
        anchors = {}
        for name, session in self.manager.sessions.items():
            offset = self.scroll.get(name, 0)
            if offset <= 0 or name not in self.lines or name not in ready:
                continue
            entries = list(self.lines[name])
            counts = self._anchor_counts(name, entries, line_width)
            total = sum(counts)
            start = max(0, total - min(offset, max(0, total - available)) - available)
            for index, count in enumerate(counts):
                if start < count:
                    anchors[name] = (session, offset, entries, index, start, line_width, available)
                    break
                start -= count
        return anchors

    def _restore_scroll_anchors(self, anchors: dict) -> None:
        for name, (session, offset, old, index, within, width, available) in anchors.items():
            if self.manager.sessions.get(name) is not session or self.scroll.get(name) != offset or name not in self.lines:
                continue
            new = list(self.lines[name])
            counts = self._anchor_counts(name, new, width)
            candidates = [i for i, entry in enumerate(new) if entry is old[index]]
            if not candidates and index == len(old) - 1:
                candidates = [i for i, entry in enumerate(new) if entry.startswith(old[index])]
            if not candidates:
                # The visible entry was evicted; show the earliest retained text.
                self.scroll[name] = max(0, sum(counts) - available)
                continue
            def score(candidate: int) -> tuple[int, int]:
                previous = index > 0 and candidate > 0 and old[index - 1] is new[candidate - 1]
                following = index + 1 < len(old) and candidate + 1 < len(new) and old[index + 1] is new[candidate + 1]
                return (int(previous) + int(following), -abs(candidate - index))
            selected = max(candidates, key=score)
            start = sum(counts[:selected]) + min(within, counts[selected] - 1)
            self.scroll[name] = max(0, sum(counts) - available - start)

    @staticmethod
    def _entry_positions(entry: str, width: int) -> list[tuple[int, int]]:
        positions = []
        for line_number, line in enumerate(safe_text(entry).split("\n")):
            character = 0
            for part in _wrap_cells(line, width):
                positions.append((line_number, character))
                character += len(part)
        return positions

    def resize_scrollback(self, old_size: os.terminal_size, new_size: os.terminal_size) -> None:
        """Keep the visible text near the top after rewrapping."""
        old_width, old_height = max(40, old_size.columns), max(12, old_size.lines)
        new_width, new_height = max(40, new_size.columns), max(12, new_size.lines)
        _, old_gutter, old_available = self._layout(old_width, old_height)
        _, new_gutter, new_available = self._layout(new_width, new_height)
        views = [(name, self.lines.get(name, ()), offset, len(old_gutter), len(new_gutter))
                 for name, offset in self.scroll.items() if offset > 0]
        if self.system_scroll > 0:
            views.append((None, self.system_lines, self.system_scroll, 0, 0))
        if self.inbox_view and self.inbox_scroll > 0:
            offset = self._resize_view_offset(self._inbox_entries(), self.inbox_scroll,
                                              old_width - 1, new_width - 1, old_available, new_available)
            if offset is not None:
                self.inbox_scroll = offset
        for name, entries, offset, old_indent, new_indent in views:
            new_offset = self._resize_view_offset(entries, offset, old_width - old_indent - 1,
                                                  new_width - new_indent - 1, old_available, new_available)
            if new_offset is None:
                continue
            if name is None:
                self.system_scroll = new_offset
            else:
                self.scroll[name] = new_offset
                self._anchor_row_cache.pop(name, None)

    def _resize_view_offset(self, entries, offset: int, old_width: int, new_width: int,
                            old_available: int, new_available: int) -> int | None:
        entries = list(entries)
        old_rows = [self._entry_positions(entry, old_width) for entry in entries]
        old_total = sum(map(len, old_rows))
        top = max(0, old_total - min(offset, max(0, old_total - old_available)) - old_available)
        for entry_index, rows in enumerate(old_rows):
            if top < len(rows):
                logical_line, character = rows[top]
                break
            top -= len(rows)
        else:
            return None
        new_rows = [self._entry_positions(entry, new_width) for entry in entries]
        candidates = [i for i, (line, start) in enumerate(new_rows[entry_index])
                      if line == logical_line and start <= character]
        row = candidates[-1] if candidates else 0
        new_top = sum(len(rows) for rows in new_rows[:entry_index]) + row
        return max(0, sum(map(len, new_rows)) - new_available - new_top)

    def _capture_inbox_anchor(self):
        if not self.inbox_view or self.inbox_scroll <= 0:
            return None
        size = shutil.get_terminal_size((100, 30))
        width, height = max(40, size.columns), max(12, size.lines)
        _, _, available = self._layout(width, height)
        snapshot = self._last_inbox_render
        items = (snapshot[0] if snapshot is not None and snapshot[1:] == (width, available, self.inbox_scroll)
                 else self._inbox_items())
        counts = [self._entry_rows(text, width - 1) for _, text in items]
        total = sum(counts)
        top = max(0, total - min(self.inbox_scroll, max(0, total - available)) - available)
        for index, count in enumerate(counts):
            if top < count:
                return (self.inbox_scroll, items, index, top, width - 1, available)
            top -= count
        return None

    def _restore_inbox_anchor(self, anchor) -> None:
        if anchor is None or not self.inbox_view or self.inbox_scroll != anchor[0]:
            return
        _, old, index, within, width, available = anchor
        new = self._inbox_items()
        counts = [self._entry_rows(text, width) for _, text in new]
        candidates = [i for i, item in enumerate(new) if item[0] == old[index][0]]
        if not candidates:
            self.inbox_scroll = max(0, sum(counts) - available)
            return
        def score(candidate: int) -> tuple[int, int]:
            previous = index > 0 and candidate > 0 and old[index - 1][0] == new[candidate - 1][0]
            following = index + 1 < len(old) and candidate + 1 < len(new) and old[index + 1][0] == new[candidate + 1][0]
            return (int(previous) + int(following), -abs(candidate - index))
        selected = max(candidates, key=score)
        start = sum(counts[:selected]) + min(within, counts[selected] - 1)
        self.inbox_scroll = max(0, sum(counts) - available - start)

    @staticmethod
    def _acp_option_ids(request: dict) -> list[str]:
        if request.get("method") != "session/request_permission":
            return []
        params = request.get("params")
        options = params.get("options") if isinstance(params, dict) else None
        if not isinstance(options, list) or not 0 < len(options) <= 30:
            return []
        ids = [item.get("optionId") for item in options if isinstance(item, dict)]
        if (len(ids) != len(options) or any(not isinstance(item, str) or not item for item in ids)
                or len(set(ids)) != len(ids)):
            return []
        return ids

    @staticmethod
    def _approval_choices(request: dict) -> list[str]:
        if request.get("method") in ("terminal/create", "_kiro/terminal/write"):
            return ["allow", "deny"]
        if request.get("method") == "cofai/claude_permission":
            return ["allow", "deny"]
        if request.get("method") == "session/request_permission":
            ids = Hub._acp_option_ids(request)
            options = request["params"]["options"] if ids else []
            formatted = []
            for index, (option, option_id) in enumerate(zip(options, ids), 1):
                parts = []
                for field in ("name", "kind"):
                    value = option.get(field)
                    if isinstance(value, str) and value:
                        rendered = json.dumps(value, ensure_ascii=False) if len(value) <= 160 else "[too long; review request]"
                        parts.append(f"{field}={rendered}")
                rendered_id = json.dumps(option_id, ensure_ascii=False) if len(option_id) <= 256 else "[too long; review request]"
                parts.append(f"id={rendered_id}")
                formatted.append(f"{index}: " + " ".join(parts))
            return formatted
        if request.get("method") not in ("item/commandExecution/requestApproval", "item/fileChange/requestApproval"):
            return []
        params = request.get("params")
        return approval_choices(params) if isinstance(params, dict) else []

    def _record_task(self, name: str, text: str) -> None:
        label = " ".join(safe_text(text).split())
        if len(label) > 120:
            label = label[:117] + "..."
        self.tasks[name] = label
        self.activity.append(f"{name}: submitted - {label}")

    def poll(self) -> bool:
        logs_changed = self._tools.poll() | self._api.poll(self) | self._youtube.poll(self) | self._poll_logs()
        if (self.inbox_view and self.inbox_scroll > 0 and self._command_events.empty() and
                self._role_events.empty() and self._pixel_results.empty() and
                all(session.events.empty() for session in self.manager.sessions.values())):
            # Defer anything arriving just after this snapshot to the next
            # poll, so it can be anchored without re-wrapping an idle trail.
            for name, session in list(self.manager.sessions.items()):
                self._prune_request_references(name, session)
            return logs_changed
        inbox_anchor = self._capture_inbox_anchor()
        if self._command_events.empty():
            changed = logs_changed
        else:
            settings_anchors = self._capture_scroll_anchors(set(self.manager.sessions))
            changed = self._poll_command_settings() or logs_changed
            self._restore_scroll_anchors(settings_anchors)
        changed = self._poll_roles() or changed
        try:
            workspace, entries = self._verification_results.get_nowait()
        except queue.Empty:
            pass
        else:
            self._verification_worker = None
            if self.workspace == workspace:
                self._show_list('Verification report', entries)
                changed = True
        try:
            frames, source, art_notice = self._pixel_results.get_nowait()
            self._pixel_loading = False
            if frames is not None:
                self._pixel_frames = frames
                self._pixel_source = source
            if art_notice:
                self.notice = art_notice
            changed = True
        except queue.Empty:
            pass
        # A scrolled session that receives an event after this snapshot is
        # handled on the next poll, when an anchor can be captured first.
        for name, session in list(self._new_agent_models.items()):
            if self.manager.sessions.get(name) is not session or session.status in {"error", "disconnected", "closed"}:
                del self._new_agent_models[name]
            elif session.status == "ready":
                del self._new_agent_models[name]
                try:
                    self.manager.list_models(name)
                    self.lines[name].append("[Choose a model] Loading provider model information; no prompt sent.")
                except (RuntimeError, ValueError) as error:
                    self.lines[name].append(f"[Model discovery unavailable] {safe_text(str(error))}. Retry /models when ready.")
        ready = {name for name, session in self.manager.sessions.items() if not session.events.empty()}
        anchors = self._capture_scroll_anchors(ready)
        for name, session in list(self.manager.sessions.items()):
            if self.scroll.get(name, 0) > 0 and name not in ready:
                self._prune_request_references(name, session)
                continue
            # A chatty provider must not prevent other sessions or keyboard
            # input from being serviced. Remaining events stay ordered.
            for _ in range(MAX_EVENTS_PER_SESSION_PER_POLL):
                try:
                    event = session.events.get_nowait()
                except queue.Empty:
                    break
                changed = True
                kind = event.get("type")
                if self._agent_setup is not None:
                    self._agent_setup.event(self, name, session, kind)
                if name != self.active() and kind in ("completed", "stopped", "error", "disconnected", "provider_event", "permission_withdrawn", "terminal_approval", "terminal_input_approval", "terminal_input_invalidated", "terminal_rejected", "agent_command_activity", "models", "models_error", "model_changed", "model_error", "user_command_output", "user_command_finished", "user_command_error"):
                    self.unread.add(name)
                if kind in {"user_command_output", "user_command_started", "user_command_cancel_requested", "user_command_finished", "user_command_error"}:
                    entry = self._user_runs.get(name)
                    if entry is None or entry[0] is not session or entry[1] is not event.get("_user_run"):
                        continue
                    if kind == "user_command_output":
                        stream = event.get("stream")
                        chunk = event.get("text")
                        if stream in {"stdout", "stderr"} and isinstance(chunk, str):
                            self._append_display_chunk(name, f"[Command {stream}] ", safe_text(chunk))
                    elif kind == "user_command_started":
                        self.lines[name].append("[User command started]")
                    elif kind == "user_command_cancel_requested":
                        self.lines[name].append("[User command cancellation requested; awaiting outcome]")
                    elif kind == "user_command_error":
                        self.lines[name].append(f"[User command error] {safe_text(event.get('message', 'unknown error'))}")
                        if name == self.active() and self.notice.startswith("User command"):
                            self.notice = ("User command rejected before starting; see the session above."
                                           if event.get("rejected_before_start") is True else
                                           "User command failed or its outcome is uncertain; see the session above.")
                        del self._user_runs[name]
                    else:
                        outcome = event.get("outcome")
                        if isinstance(outcome, dict):
                            result = safe_text(json.dumps(outcome, ensure_ascii=False))
                        else:
                            result = "outcome unavailable"
                        self.lines[name].append(f"[User command outcome] {result}")
                        if event.get("truncated") is True:
                            self.lines[name].append("[Command output truncated]")
                        if name == self.active() and self.notice.startswith("User command"):
                            if isinstance(outcome, dict) and outcome.get("kind") == "exited" and type(outcome.get("detail")) is int:
                                self.notice = f"User command exited with code {outcome['detail']}."
                            else:
                                self.notice = f"User command outcome: {safe_text(outcome.get('kind', 'unknown') if isinstance(outcome, dict) else 'unknown')}."
                        del self._user_runs[name]
                elif kind == "permission_withdrawn":
                    self.lines[name].append(f"[Provider withdrew permission request] {safe_text(event.get('request_id', ''))}")
                    self.activity.append(f"{name}: provider withdrew a permission request")
                elif kind == "terminal_rejected":
                    self.lines[name].append("[Agent terminal request rejected: invalid or unsupported parameters; no command started]")
                    self.activity.append(f"{name}: Agent terminal request rejected")
                elif kind == "agent_command_activity":
                    state = event.get("state")
                    labels = {
                        "policy_denied": "Agent command denied by user-only policy",
                        "policy_approved": "Agent command approved by automatic policy",
                        "user_approved": "Agent command approved by user",
                        "user_denied": "Agent command denied by user",
                        "launch_requested": "Agent command launch requested",
                        "start_failed": "Agent command failed to start",
                        "cancelled": "Agent command cancelled",
                        "timed_out": "Agent command timed out",
                        "input_policy_denied": "Agent terminal input denied by user-only policy",
                        "input_policy_approved": "Agent terminal input approved by automatic policy",
                        "input_user_approved": "Agent terminal input approved by user",
                        "input_user_denied": "Agent terminal input denied by user",
                        "input_withdrawn": "Agent terminal input withdrawn",
                        "input_pipe_written": "Agent terminal input accepted by pipe",
                    }
                    if state == "exited" and type(event.get("exit_code")) is int:
                        label = f"Agent command exited with code {event['exit_code']}"
                    else:
                        label = labels.get(state)
                    if label:
                        self.lines[name].append(f"[{label}]")
                        self.activity.append(f"{name}: {label}")
                elif kind == "terminal_approval":
                    request = event.get("request")
                    with session.lock:
                        if not isinstance(request, dict) or session.approvals.get(request.get("id")) is not request:
                            continue
                        handle = self._request_handle(name, request["id"], request)
                        preview = json.dumps(request.get("_cofai_command_preview", {}), ensure_ascii=False)
                    self.lines[name].append(f"[Command approval {handle}] {safe_text(preview)}")
                    self.lines[name].append(f"/request {handle} | /approve {handle} allow|deny")
                elif kind == "terminal_input_approval":
                    request = event.get("request")
                    with session.lock:
                        if not isinstance(request, dict) or session.approvals.get(request.get("id")) is not request:
                            continue
                        handle = self._request_handle(name, request["id"], request)
                        count = event.get("bytes")
                        if type(count) is not int or not 1 <= count <= 8192:
                            continue
                    self.lines[name].append(f"[Terminal input approval {handle}] {count} bytes; /request {handle} to review")
                    self.lines[name].append(f"/approve {handle} allow|deny")
                elif kind == "terminal_input_invalidated":
                    self.lines[name].append("[Pending terminal input withdrawn because the terminal was stopped]")
                elif kind == "provider_event":
                    message = event.get("message", {})
                    if not isinstance(message, dict) or not isinstance(message.get("params", {}), dict):
                        self.lines[name].append("[Ignored malformed provider event]")
                        continue
                    method = message.get("method", "")
                    params = message.get("params", {})
                    update = params.get("update", {}) if method == "session/update" else {}
                    if not (event.get("replay") and isinstance(update, dict) and
                            update.get("sessionUpdate") in ("agent_message_chunk", "user_message_chunk") and
                            isinstance(update.get("content"), dict) and isinstance(update["content"].get("text"), str)):
                        self._flush_replay_cr(name)
                    # The manager removes resolved requests before this UI
                    # event is rendered. Do not clear by provider ID here: a
                    # newer request may already have reused it. The identity-
                    # based prune below removes only genuinely stale answers.
                    if "id" in message:
                        rendered = json.dumps(params, ensure_ascii=False)
                        label = "Input request" if method == "item/tool/requestUserInput" else "Approval"
                        handle = ""
                        if hasattr(session, "lock") and hasattr(session, "approvals"):
                            with session.lock:
                                if session.approvals.get(message["id"]) is message:
                                    handle = f" ({self._request_handle(name, message['id'], message)})"
                        self.lines[name].append(f"{label}{handle} | ID {_display_request_id(message['id'])}: {safe_text(rendered)}")
                        choices = self._approval_choices(message)
                        if choices:
                            label = ("Claude choices" if method == "cofai/claude_permission" else
                                     "ACP options" if method == "session/request_permission" else "Codex choices")
                            if method == "session/request_permission":
                                self.lines[name].append(f"[{label}]\n" + "\n".join(choices))
                            else:
                                self.lines[name].append(f"[{label}] " + ", ".join(choices))
                    elif method == "cofai/unsupported_request":
                        rejected = params.get("method", "unknown") if isinstance(params, dict) else "unknown"
                        self.lines[name].append(f"[Unsupported provider request, rejected] {safe_text(rejected)}")
                    elif method == "cofai/claude_permission_cancelled":
                        self.lines[name].append(f"[Claude withdrew permission request] {safe_text(params.get('requestId', ''))}")
                    elif method == "cofai/claude_confirmed":
                        self.lines[name].append("[Claude confirmed the session ID]")
                    elif method == "cofai/claude_history":
                        history = params.get("text")
                        if isinstance(history, str):
                            self.lines[name].append("[Claude history is provider-supplied; tool summaries do not verify execution]")
                            self.lines[name].append("[Session ID confirmation is pending]")
                            if params.get("truncated") is True:
                                self.lines[name].append("[Earlier history omitted; showing the last 100,000 characters]")
                            self._append_display_chunk(name, "[History] ", safe_text(history.replace("\r\n", "\n")))
                    elif method == "cofai/claude_history_unavailable":
                        self.lines[name].append("[Claude history was unavailable; the session may still be resumed]")
                    elif method == "cofai/resumed_history":
                        self.lines[name].append("[Resumed provider history: up to the last 50 turns]")
                        history = params.get("messages", [])
                        for item in history if isinstance(history, list) else []:
                            if isinstance(item, dict) and item.get("role") in ("user", "agent"):
                                text = str(item.get('text', '')).replace("\r\n", "\n")
                                self.lines[name].append(f"[History] {'You' if item['role'] == 'user' else 'Agent'}: {safe_text(text)}")
                    elif method == "item/started":
                        item = params.get("item", {})
                        if isinstance(item, dict) and item.get("type") in ("commandExecution", "fileChange"):
                            self.lines[name].append(f"[Requested {item['type']}] {safe_text(json.dumps(item, ensure_ascii=False))}")
                    elif method == "item/completed":
                        item = params.get("item", {})
                        if isinstance(item, dict) and item.get("type") in ("commandExecution", "fileChange"):
                            self.lines[name].append(f"[{safe_text(item['type'])}: {safe_text(item.get('status', 'status not reported'))}]")
                    elif method == "item/agentMessage/delta":
                        delta = self._conversation_delta(event)
                        if isinstance(delta, str):
                            self._append_response(name, delta)
                        else:
                            self.lines[name].append("[Ignored malformed provider text]")
                    elif method == "session/update":
                        update = params.get("update", {})
                        content = update.get("content", {}) if isinstance(update, dict) else {}
                        if (isinstance(update, dict) and update.get("sessionUpdate") == "agent_message_chunk"
                                and isinstance(content, dict) and isinstance(content.get("text"), str)):
                            if event.get("replay"):
                                self._append_replay(name, "Agent", content["text"])
                            else:
                                self._append_response(name, self._conversation_delta(event))
                        elif (isinstance(update, dict) and event.get("replay")
                              and update.get("sessionUpdate") == "user_message_chunk"
                              and isinstance(content, dict) and isinstance(content.get("text"), str)):
                            self._append_replay(name, "You", content["text"])
                        elif isinstance(update, dict) and update.get("sessionUpdate") in ("tool_call", "tool_call_update"):
                            # ACP tool lifecycle is independent of the agent's
                            # final answer. Display only provider-supplied
                            # status/title and never assume success.
                            title = update.get("title", "Tool")
                            status = update.get("status", "update")
                            self.lines[name].append(f"[Tool: {safe_text(title)} | {safe_text(status)}]")
                        elif isinstance(update, dict) and update.get("sessionUpdate") == "config_option_update":
                            self.lines[name].append("[Provider updated session settings; use /models to inspect available models]")
                elif kind in ("ready", "completed", "stopped", "error", "disconnected", "cancel_requested", "cancel_error"):
                    self._flush_replay_cr(name)
                    if kind in ("error", "disconnected") and session.status in {"error", "disconnected"}:
                        self._command_pending.pop(name, None)
                        self._schedule_backend_disposal(name, session)
                    if kind in ("completed", "stopped", "error", "disconnected"):
                        self.answers = {key: value for key, value in self.answers.items() if key[0] != name}
                        self._answer_requests = {key: value for key, value in self._answer_requests.items() if key[0] != name}
                        label = self.tasks.pop(name, None)
                        description = {"completed": "turn completed", "stopped": "turn stopped",
                                       "error": "error", "disconnected": "disconnected"}[kind]
                        self.activity.append(f"{name}: {description}" + (f" - {label}" if label else ""))
                    if kind == "completed":
                        self._remember_completed_session(name, session)
                        final_text = event.get("final_text")
                        if not self.current_response[name] and name not in self._response_pending_cr and isinstance(final_text, str) and final_text:
                            if event.get("final_text_truncated") is True:
                                self.lines[name].append("[Earlier response text omitted; showing the last 100,000 characters]")
                            self._append_response(name, final_text)
                            if event.get("final_text_truncated") is True:
                                self.current_truncated.add(name)
                    if kind in ("completed", "stopped", "error", "disconnected"):
                        self._flush_response_cr(name)
                    if kind == "completed":
                        self.responses[name] = self.current_response[name]
                        if name in self.current_truncated:
                            self.response_truncated.add(name)
                        else:
                            self.response_truncated.discard(name)
                    self.lines[name].append(f"[{kind}] {safe_text(event.get('status', event.get('message', event.get('reason', ''))))}")
                    if kind == "disconnected" and event.get("diagnostic"):
                        self.lines[name].append(f"[Provider diagnostic] {safe_text(event['diagnostic'])}")
                        diagnostic = str(event["diagnostic"]).casefold()
                        if "home directory" in diagnostic and ("not found" in diagnostic or "could not find" in diagnostic):
                            provider_name = safe_text(self.session_providers.get(name, "PROVIDER"))
                            if provider_name in {'kiro', 'codex'} and windows_profile_lookup()[0] == 'unavailable':
                                probe = 'probe-kiro-startup.py --engine v1' if provider_name == 'kiro' else 'probe-codex-startup.py'
                                self.lines[name].append(f'[Windows profile lookup is unavailable. Run python scripts/{probe} in your normal Windows terminal; a home override may not fix this.]')
                            else:
                                self.lines[name].append(f'[Check provider home: /provider home {provider_name} "ABSOLUTE-DIRECTORY"; see /help]')
                elif kind == "unsupported_request":
                    self.lines[name].append(f"[Unsupported provider request, rejected] {safe_text(event.get('method', 'unknown'))}")
                elif kind == "models":
                    result = event.get("result", {})
                    if result.get('source') == 'config':
                        self.lines[name].append('[Configured model IDs only; availability and price are not verified. /model may select another exact ID.]')
                    if name == self.active() and self.notice in ("Loading model information for the selected session.", "Connecting; provider models will appear when ready. No prompt sent."):
                        self.notice = "Model information received."
                    if result.get("source") == "startup":
                        self.lines[name].append("[Models supplied at session startup; availability may have changed]")
                        if result.get("current"):
                            self.lines[name].append(f"[Model reported at startup] {safe_text(result['current'])}")
                    elif result.get("source") == "confirmed":
                        self.lines[name].append("[Models supplied at last confirmed change; availability may have changed]")
                        if result.get("current"):
                            self.lines[name].append(f"[Model confirmed at that time] {safe_text(result['current'])}")
                    elif result.get("source") == "update":
                        self.lines[name].append("[Models from latest provider settings update; availability may have changed]")
                        if result.get("current"):
                            self.lines[name].append(f"[Model reported in that update] {safe_text(result['current'])}")
                    self.lines[name].append("[Provider models] " + ", ".join(
                        safe_text(item.get("id", "")) for item in result.get("models", []) if isinstance(item, dict)
                    ))
                    for item in result.get("models", []):
                        if isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"]:
                            label = safe_text(item.get("name") or item["id"])
                            self.lines[name].append(f"  {label} | ID: {safe_text(item['id'])}")
                    if self._agent_setup is not None and self._agent_setup.session is session:
                        self.lines[name].append("Choose with /setup model MODEL_ID, or /setup default to keep the current model. Context is still local.")
                    else:
                        self.lines[name].append("Select with /model MODEL_ID (quote IDs containing spaces), or send a message to use the provider default/current model.")
                    if result.get("has_more"):
                        self.lines[name].append("[Additional models exist; this view is limited to five pages.]")
                elif kind == "models_error":
                    self.lines[name].append(f"[Model list error] {safe_text(event.get('message', 'unknown error'))}")
                    if self._agent_setup is not None and self._agent_setup.session is session:
                        self.lines[name].append("No model list available. Retry /models, use /setup model KNOWN_ID, or /setup default.")
                    else:
                        self.lines[name].append("No model list available. Retry /models, use /model KNOWN_ID, or send a message with the provider default/current model.")
                    if name == self.active() and self.notice in ("Loading model information for the selected session.", "Connecting; provider models will appear when ready. No prompt sent."):
                        self.notice = "Could not load model information; see the session above."
                elif kind == "model_changed":
                    label = "Provider accepted model request" if event.get("provider") == "claude" else "Provider confirmed model"
                    self.lines[name].append(f"[{label}] {safe_text(event.get('model', ''))}")
                    if name == self.active() and self.notice == "Model change requested; waiting for provider confirmation.":
                        self.notice = f"{label}: {safe_text(event.get('model', ''))}."
                elif kind == "model_error":
                    self.lines[name].append(f"[Model change error] {safe_text(event.get('message', 'unknown error'))}")
                    if name == self.active() and self.notice == "Model change requested; waiting for provider confirmation.":
                        self.notice = "Model change failed or was not confirmed; see the session above."
                self._tools.observe(name, session, event)
            self._prune_request_references(name, session)
        self._restore_scroll_anchors(anchors)
        self._restore_inbox_anchor(inbox_anchor)
        return changed

    @staticmethod
    def _conversation_delta(event: dict) -> str | None:
        """Extract live assistant text only; never requests or replayed history."""
        if event.get('type') != 'provider_event' or event.get('replay'):
            return None
        message = event.get('message')
        if not isinstance(message, dict) or 'id' in message:
            return None
        params = message.get('params')
        if not isinstance(params, dict):
            return None
        if message.get('method') == 'item/agentMessage/delta':
            text = params.get('delta')
        elif message.get('method') == 'session/update':
            update = params.get('update')
            if not isinstance(update, dict) or update.get('sessionUpdate') != 'agent_message_chunk':
                return None
            content = update.get('content')
            text = content.get('text') if isinstance(content, dict) else None
        else:
            return None
        return text if isinstance(text, str) else None

    def _append_response(self, name: str, chunk: str) -> None:
        if name in self._response_pending_cr:
            self._response_pending_cr.discard(name)
            chunk = "\r" + chunk
        if chunk.endswith("\r"):
            self._response_pending_cr.add(name)
            chunk = chunk[:-1]
        chunk = safe_text(chunk.replace("\r\n", "\n"))
        self._log_message(name, 'Agent', chunk, stream=True)
        combined = self.current_response[name] + chunk
        if len(combined) > MAX_SHARE_RESPONSE_CHARS:
            self.current_truncated.add(name)
        self.current_response[name] = combined[-MAX_SHARE_RESPONSE_CHARS:]
        self._append_display_chunk(name, "Agent: ", chunk)

    def _flush_response_cr(self, name: str) -> None:
        if name in self._response_pending_cr:
            self._response_pending_cr.discard(name)
            self._append_response(name, "?")

    def _append_replay(self, name: str, role: str, chunk: str) -> None:
        previous_role = self._replay_pending_cr.pop(name, None)
        if previous_role == role:
            chunk = "\r" + chunk
        elif previous_role is not None:
            self._append_display_chunk(name, f"[History] {previous_role}: ", "?")
        if chunk.endswith("\r"):
            self._replay_pending_cr[name] = role
            chunk = chunk[:-1]
        prefix = f"[History] {role}: "
        self._append_display_chunk(name, prefix, safe_text(chunk.replace("\r\n", "\n")))

    def _flush_replay_cr(self, name: str) -> None:
        role = self._replay_pending_cr.pop(name, None)
        if role is not None:
            self._append_display_chunk(name, f"[History] {role}: ", "?")

    def _append_display_chunk(self, name: str, prefix: str, chunk: str) -> None:
        # Split long streams into bounded deque entries so scrollback eviction
        # also bounds memory, including when a provider sends one huge chunk.
        while chunk:
            lines = self.lines[name]
            if not lines or not lines[-1].startswith(prefix) or len(lines[-1]) >= MAX_DISPLAY_CHUNK_CHARS:
                lines.append(prefix)
            room = MAX_DISPLAY_CHUNK_CHARS - len(lines[-1])
            lines[-1] += chunk[:room]
            chunk = chunk[room:]

    def _session_header(self, width: int) -> str:
        names = self.names()
        active = self.active()
        if not names or active is None:
            return "No sessions"
        # Keep the selected tab and its status visible even when many tabs or
        # a long session name exceed the width of the terminal.
        index = self.selected
        position = f"[{index + 1}/{len(names)}] "
        status = f" [{self.manager.sessions[active].status}]"
        marker = "*" if active in self.unread else ""
        available = max(1, width - len(position) - len(status) - len(marker) - 2)
        display = _shorten_name(safe_text(active), available)
        header = f"{position}>{display}{marker}{status}"
        hidden_unread = len(self.unread - {active})
        suffix = f"  {hidden_unread} other unread" if hidden_unread else ""
        return header + (suffix if cells(header) + cells(suffix) < width else "")

    def _wrapped_body(self, width: int) -> list[str]:
        active = self.active()
        body = tuple(self.lines.get(active, ())) if active else tuple(self.system_lines)
        key = (active, width, body)
        if key == self._wrap_cache_key:
            return self._wrap_cache
        entries: list[list[str]] = []
        start = 0
        previous = self._wrap_cache_key
        if previous is not None and previous[:2] == key[:2]:
            old_body = previous[2]
            # A full deque drops its oldest entry when a new one arrives.
            if old_body and len(old_body) == len(body) and old_body[1:] == body[:-1]:
                entries = self._wrapped_entries[1:]
                start = len(body) - 1
            else:
                while start < min(len(old_body), len(body)) and old_body[start] == body[start]:
                    start += 1
                entries = self._wrapped_entries[:start]
        for entry in body[start:]:
            lines: list[str] = []
            for line in safe_text(entry).split("\n"):
                lines.extend(_wrap_cells(line, width - 1))
            entries.append(lines)
        wrapped = [line for entry in entries for line in entry]
        self._wrap_cache_key = key
        self._wrap_cache = wrapped
        self._wrapped_entries = entries
        return wrapped

    def _layout(self, width: int, height: int) -> tuple[list[str], str, int]:
        """Choose header and scroll area together so resizing keeps scrolling accurate."""
        workspace = safe_text(self.workspace).replace("\n", " ").replace("\t", " ")
        title = "ACTIVITY TRAIL" if self.inbox_view else "CRYSTAL TRAIL"
        if self.plain:
            prefix = "Cof-Ai | "
            ending = " | INBOX" if self.inbox_view else ""
            header = [prefix + _workspace_label(workspace, max(0, width - 1 - cells(prefix + ending))) + ending,
                      self._session_header(width - 1)]
            gutter = ""
        elif width >= 70 and height >= 18:
            prefix = "   > ^ <       \\  /    "
            others = [f"{safe_text(name)} [{safe_text(self.manager.sessions[name].status)}]" +
                      (" *" if name in self.unread else "") for name in self.names() if name != self.active()]
            activity = " | ".join(others) if others else "/inbox: trail | /requests: review"
            if self._pixel_frames:
                companion, crystal = self._pixel_frames
                sprite_width = max(visible_width(row) for row in crystal)
                header = []
                pixel_activity = " | ".join(others) if others else ("No other sessions" if self.active() else "Ready when you are.")
                labels = ["COF-AI / " + title, workspace, None, pixel_activity, "/inbox: trail | /requests: review"]
                for index in range(max(5, len(companion), len(crystal))):
                    left = companion[index] if index < len(companion) else ' ' * visible_width(companion[0])
                    right = crystal[index] if index < len(crystal) else ' ' * sprite_width
                    art = " " + left + "  " + right + "    "
                    label = (self._session_header(max(1, width - visible_width(art) - 1)) if index == 2 else
                             _workspace_label(workspace, max(0, width - visible_width(art) - 1)) if index == 1 else
                             labels[index] if index < len(labels) else "")
                    header.append(art + (label or ""))
            else:
                workspace_prefix = r"   ( o.o )      /<>\      "
                header = [r"    /\_/\      .  /\  .    COF-AI / " + title,
                          workspace_prefix + _workspace_label(workspace, max(0, width - 1 - cells(workspace_prefix))),
                          prefix + self._session_header(max(1, width - len(prefix) - 1)),
                          r"    . * .        \/       " + activity]
            gutter = "  | " if self.active() else ""
        elif height >= 16:
            workspace_prefix = " (o.o)  "
            header = [r" /\_/\  COF-AI / " + title,
                      workspace_prefix + _workspace_label(workspace, max(0, width - 1 - cells(workspace_prefix))),
                      self._session_header(width - 1)]
            gutter = "  | " if self.active() else ""
        else:
            header = ["COF-AI / " + title, self._session_header(width - 1)]
            gutter = ""
        pending = 0
        for session in self.manager.sessions.values():
            with getattr(session, "lock", nullcontext()):
                pending += len(getattr(session, "approvals", {}))
        if pending:
            # Replace a secondary header line instead of changing the height
            # of scrollback as requests arrive or are resolved.
            reminder = f"! NEEDS REVIEW: {pending} | /requests | Tab review"
            if self.plain or height < 16:
                header[0] = "COF-AI | " + reminder
            else:
                header[1] = reminder
        return header, gutter, max(1, height - len(header) - 5)

    def _inbox_items(self) -> list[tuple[tuple, str]]:
        """Build a live overview from session state and recorded activity."""
        entries = [(('heading',), "ACTIVITY TRAIL  |  /back: conversation"), (('blank',), "")]
        active = self.active()
        for name, session in self.manager.sessions.items():
            with getattr(session, "lock", nullcontext()):
                pending = len(getattr(session, "approvals", {}))
                status = safe_text(session.status)
            selected = ">" if name == active else " "
            unread = " *" if name in self.unread else ""
            entries.append((("session", name), f"{selected} o {safe_text(name)} [{status}]{unread}"))
            if name in self.tasks:
                entries.append((("task", name), f"  | Submitted: {safe_text(self.tasks[name])}"))
            if pending:
                entries.append((("review", name), f"  ! NEEDS REVIEW: {pending} pending; /requests"))
            entries.append((("separator", name), "  |"))
        if self.activity:
            entries.append((("activity-heading",), "  + Recent activity"))
            # Retain the record in the key so its identity cannot be reused
            # while a rendered snapshot still refers to it.
            entries.extend((("activity", id(item), item), f"  | {safe_text(item)}") for item in list(self.activity)[-20:])
        if not self.manager.sessions:
            entries.append((("empty",), "  o No sessions. Use /agent new to begin."))
        return entries

    def _inbox_entries(self) -> list[str]:
        return [text for _, text in self._inbox_items()]

    def _inbox_body(self, width: int) -> list[str]:
        return [line for entry in self._inbox_entries() for line in _wrap_cells(entry, max(1, width - 1))]

    def scroll_by(self, amount: int) -> None:
        panel = getattr(self, '_review_panel', None)
        if panel is not None and panel.valid(self):
            panel.offset = max(0, panel.offset - amount)
            return
        size = shutil.get_terminal_size((100, 30))
        width, height = max(40, size.columns), max(12, size.lines)
        _, gutter, available = self._layout(width, height)
        body = self._inbox_body(width) if self.inbox_view else self._wrapped_body(width - len(gutter))
        limit = max(0, len(body) - available)
        if self.inbox_view:
            self.inbox_scroll = max(0, min(limit, self.inbox_scroll + amount))
            return
        name = self.active()
        offset = self.scroll.get(name, 0) if name else self.system_scroll
        offset = max(0, min(limit, offset + amount))
        if name:
            self.scroll[name] = offset
            if offset == 0:
                self._anchor_row_cache.pop(name, None)
        else:
            self.system_scroll = offset

    def render(self) -> str:
        size = shutil.get_terminal_size((100, 30))
        width, height = max(40, size.columns), max(12, size.lines)
        panel = getattr(self, '_review_panel', None)
        if panel is not None:
            if panel.valid(self):
                return panel.render(self, width, height)
            self._review_panel = None
        active = self.active()
        header, gutter, available = self._layout(width, height)
        if self.inbox_view:
            gutter = ""
            items = self._inbox_items()
            wrapped = [line for _, entry in items for line in _wrap_cells(entry, max(1, width - 1))]
            offset = self.inbox_scroll
            self._last_inbox_render = (items, width, available, self.inbox_scroll)
        else:
            self._last_inbox_render = None
            wrapped = self._wrapped_body(width - len(gutter))
            offset = self.scroll.get(active, 0) if active else self.system_scroll
        offset = min(offset, max(0, len(wrapped) - available))
        end = max(0, len(wrapped) - offset)
        border = ("---o" + "-" * max(0, min(width - 1, 100) - 4)) if not self.plain else "-" * min(width - 1, 100)
        visible = wrapped[max(0, end - available):end]
        body = []
        for line in visible:
            if gutter and (line.startswith("You: ") or line.startswith("Agent: ") or line.startswith("[History] ")):
                prefix = "  o "
            elif gutter and (line.startswith("Approval ") or line.startswith("[Terminal input approval")):
                prefix = "  ! "
            else:
                prefix = gutter
            body.append((prefix, line))
        body.extend((gutter, "") for _ in range(available - len(body)))
        draft = safe_text(self.draft).replace("\n", " ").expandtabs(4)
        if active:
            position = f"[{self.selected + 1}/{len(self.names())}]"
            name_width = max(1, min(40, width - len(position) - 20))
            recipient = _shorten_name(safe_text(active).replace("\n", " "), name_width)
            prompt = f"{position} TO {recipient} > "
        else:
            prompt = "> "
        visible_width = max(1, width - cells(prompt) - 1)
        composer = ("~" + suffix_cells(draft, visible_width - 1)) if cells(draft) > visible_width else draft
        def accent(value: str, code: str) -> str:
            return f"\x1b[{code}m{value}\x1b[0m" if self.color else value
        output = [clip_styled(line, width - 1) if '\x1b' in line else prefix_cells(line, width - 1) for line in header]
        if self.color and not self.plain and not (self._pixel_frames and width >= 70 and height >= 18):
            output[0] = accent(output[0], "36")
        output.append(accent(border, "32"))
        from .reply_format import style_reply
        in_code = False
        for previous_line in wrapped[:max(0, end - available)]:
            if previous_line.removeprefix('Agent: ').lstrip().startswith(('```', '~~~')):
                in_code = not in_code
        for prefix, line in body:
            clipped = prefix_cells(prefix + line, width - 1)
            content = clipped[len(prefix):]
            if self.color:
                content = style_reply(content, code=in_code)
            if line.removeprefix('Agent: ').lstrip().startswith(('```', '~~~')):
                in_code = not in_code
            output.append(accent(clipped[:len(prefix)], "33" if prefix == "  ! " else "32") + content if prefix else content)
        if width < 60:
            help_line = "Ctrl+U clear | <-/-> | PgUp/Dn | " + ("/back" if self.inbox_view else "/help")
        else:
            help_line = ("Ctrl+U clear | Left/Right session | Up/Down history | PgUp/PgDn scroll | /back" if self.inbox_view else
                         "Ctrl+U clear | Left/Right session | Up/Down history | PgUp/PgDn scroll | /help")
        notice = safe_text(self.notice).replace("\n", " ").expandtabs(4)
        output.extend([accent(border, "32"), prefix_cells(notice, width - 1),
                       prefix_cells(help_line, width - 1),
                       prefix_cells(prompt + composer, width - 1)])
        return "\x1b[2J\x1b[H" + "\n".join(output)


def _frame_update(frame: str, previous: str | None) -> str:
    """Repaint changed rows, keeping the composer cursor in place."""
    if previous is None:
        return frame
    lines = frame.removeprefix('\x1b[2J\x1b[H').split('\n')
    old = previous.removeprefix('\x1b[2J\x1b[H').split('\n')
    updates = []
    for index in range(max(len(lines), len(old))):
        current = lines[index] if index < len(lines) else ''
        if index >= len(old) or current != old[index]:
            updates.append(f'\x1b[{index + 1};1H\x1b[2K{current}')
    if not updates:
        return ''
    return '\x1b[?25l' + ''.join(updates) + f'\x1b[{len(lines)};{visible_width(lines[-1]) + 1}H\x1b[?25h'


def _enable_windows_virtual_terminal():
    """Enable ANSI output when supported and return a function to restore it."""
    import ctypes
    import msvcrt
    from ctypes import wintypes

    try:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        get_mode = kernel.GetConsoleMode
        get_mode.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        get_mode.restype = wintypes.BOOL
        set_mode = kernel.SetConsoleMode
        set_mode.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        set_mode.restype = wintypes.BOOL
        handle = msvcrt.get_osfhandle(sys.stdout.fileno())
        original = wintypes.DWORD()
        if not get_mode(handle, ctypes.byref(original)):
            return None
        if original.value & 0x0004:
            return None
        if not set_mode(handle, original.value | 0x0004):
            return None
        return lambda: set_mode(handle, original.value)
    except (AttributeError, OSError, ValueError):
        return None


def main() -> None:
    parser = argparse.ArgumentParser(description="Cof-Ai terminal agent inbox")
    parser.add_argument("--workspace", type=Path, default=Path.cwd())
    args = parser.parse_args()
    if os.name != "nt" or not sys.stdin.isatty() or not sys.stdout.isatty():
        parser.error("The interactive inbox currently requires a Windows terminal")
    import msvcrt
    restore_terminal = _enable_windows_virtual_terminal()
    from .windows_input import WindowsConsoleInput
    input_reader = WindowsConsoleInput.try_open()
    input_events = deque()
    hub = None
    try:
        hub = Hub(args.workspace)
        dirty = True
        last_size = None
        previous_frame = None
        while True:
            size = shutil.get_terminal_size((100, 30))
            if size != last_size:
                if last_size is not None:
                    hub.resize_scrollback(last_size, size)
                last_size = size
                previous_frame = None
                dirty = True
            dirty = hub.poll() or dirty
            if dirty:
                frame = hub.render()
                sys.stdout.write(_frame_update(frame, previous_frame))
                previous_frame = frame
                sys.stdout.flush()
                dirty = False
            if input_reader is not None:
                if not input_events:
                    input_events.extend(input_reader.poll())
                if not input_events:
                    time.sleep(0.01)
                    continue
                kind, key = input_events.popleft()
                if kind == 'scroll':
                    hub.scroll_by(key)
                    dirty = True
                    continue
            else:
                if not msvcrt.kbhit():
                    time.sleep(0.01)
                    continue
                key = msvcrt.getwch()
            panel = getattr(hub, '_review_panel', None)
            if panel is not None and key != '\x03':
                special = (input_reader is not None and kind == 'special') or (input_reader is None and key in ('\x00', '\xe0'))
                if special and input_reader is None:
                    key = msvcrt.getwch()
                panel.key(hub, key, special)
                dirty = True
                continue
            if key == '\t':
                session = hub.manager.sessions.get(hub.active())
                if session is not None:
                    with session.lock:
                        pending = next(iter(session.approvals.items()), None)
                        if pending:
                            handle = hub._request_handle(hub.active(), *pending)
                            hub.submit('/request ' + handle)
                dirty = True
                continue
            if (input_reader is not None and kind == 'special') or (input_reader is None and key in ("\x00", "\xe0")):
                arrow = key if input_reader is not None else msvcrt.getwch()
                if arrow in ("K", "M") and hub.names():
                    hub.select_session(hub.selected + (-1 if arrow == "K" else 1))
                elif arrow in ("H", "P"):
                    hub.navigate_command_history(older=arrow == "H")
                elif arrow in ("I", "Q"):
                    hub.scroll_by(10 if arrow == "I" else -10)
                elif arrow in ('G', 'O'):
                    hub.scroll_by(10**9 if arrow == 'G' else -(10**9))
            elif key == "\r":
                origin, workspace = hub.active(), hub.workspace
                text, hub.draft = hub.draft, ""
                hub._drafts[hub.active()] = ""
                if text.strip():
                    if hub.submit(text):
                        hub.remember_command(origin, workspace, text)
                    else:
                        hub.draft = text
            elif key == "\b":
                hub.edit_draft()
                hub.draft = hub.draft[:-1]
            elif key == "\x15":
                hub.edit_draft()
                hub.draft = ""
            elif key == "\x03":
                break
            elif key.isprintable() and len(hub.draft) < 16000:
                hub.edit_draft()
                hub.draft += key
            dirty = True
    except (EOFError, KeyboardInterrupt):
        pass
    finally:
        try:
            if hub is not None:
                hub.close()
                if hub._conversation_shutdown_warning:
                    print(hub._conversation_shutdown_warning, file=sys.stderr)
            sys.stdout.write("\x1b[0m\n")
            sys.stdout.flush()
        finally:
            try:
                if input_reader is not None:
                    input_reader.close()
            finally:
                if restore_terminal is not None:
                    restore_terminal()


if __name__ == "__main__":
    main()
