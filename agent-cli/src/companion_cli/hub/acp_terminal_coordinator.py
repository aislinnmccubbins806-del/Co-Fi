"""Coordinate one ACP session's terminal requests away from its event reader.

The owner must close the bridge/backend on fatal errors and session shutdown.
Requests are identified by object identity, not just by a provider-reusable ID.
"""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable

from .acp_terminal import AcpTerminalBridge, InputProposal, TerminalProposal, TerminalStartFailed
from .transport import TransportError


@dataclass
class _Request:
    message: dict[str, Any]
    cancelled: threading.Event = field(default_factory=threading.Event)
    phase: str = "queued"
    proposal_id: int | None = None
    terminal_id: str | None = None
    input_id: int | None = None
    release_conflict: bool = False
    kill_conflict: bool = False
    approval_published: threading.Event = field(default_factory=threading.Event)


class AcpTerminalCoordinator:
    """Bridge provider requests to one session's command service.

    ``approval`` receives the exact request object and validated proposal.
    ``fatal`` must stop the provider and close its backend; it is invoked for
    uncertain mutations, reply failures, and cleanup failures. Neither callback
    may synchronously wait for this coordinator's workers.

    The owner supplies only adapter-validated requests and must call cancel
    with the exact request returned by the adapter when it removes a request.
    """

    def __init__(self, bridge: AcpTerminalBridge, adapter: Any,
                 approval: Callable[[dict[str, Any], TerminalProposal], None],
                 fatal: Callable[[str], None], *, workers: int = 4, capacity: int = 64,
                 wait_workers: int = 2, wait_capacity: int = 16,
                 rejected: Callable[[], None] | None = None,
                 activity: Callable[[str, dict[str, Any]], None] | None = None,
                 input_approval: Callable[[dict[str, Any], InputProposal, str], None] | None = None,
                 input_invalidated: Callable[[dict[str, Any]], None] | None = None) -> None:
        if min(workers, capacity, wait_workers, wait_capacity) < 1:
            raise ValueError("Worker limits must be positive")
        self.bridge, self.adapter = bridge, adapter
        self._approval, self._fatal_callback = approval, fatal
        self._rejected = rejected
        self._activity = activity
        self._input_approval = input_approval
        self._input_invalidated = input_invalidated
        self._lock = threading.RLock()
        self._changed = threading.Condition(self._lock)
        self._closed = False
        self._failed = False
        self._requests: dict[int | str, _Request] = {}
        self._early_cancelled: dict[int, dict[str, Any]] = {}
        self._releases: dict[tuple[str, str], _Request] = {}
        self._kills: dict[tuple[str, str], _Request] = {}
        self._workers = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="cofai-acp-terminal")
        self._waiters = ThreadPoolExecutor(max_workers=wait_workers, thread_name_prefix="cofai-acp-wait")
        self._releasers = ThreadPoolExecutor(max_workers=wait_workers, thread_name_prefix="cofai-acp-release")
        self._slots = threading.BoundedSemaphore(capacity)
        self._wait_slots = threading.BoundedSemaphore(wait_capacity)
        self._release_slots = threading.BoundedSemaphore(wait_capacity)

    def _fail(self, message: str) -> None:
        with self._lock:
            if self._failed or self._closed:
                return
            self._failed = True
            for request in self._requests.values():
                request.cancelled.set()
            self._changed.notify_all()
        # Fatal handling may acquire the session manager's locks. Dispatch it
        # separately so cancellation from the provider event reader cannot
        # invert those locks or wait for process cleanup.
        threading.Thread(target=self._fatal_callback, args=(message,), daemon=True,
                         name="cofai-acp-terminal-fatal").start()

    def _schedule(self, fn: Callable[[], None], *, wait: bool = False, release: bool = False) -> None:
        slots = self._release_slots if release else self._wait_slots if wait else self._slots
        executor = self._releasers if release else self._waiters if wait else self._workers
        if not slots.acquire(blocking=False):
            raise RuntimeError("Terminal request capacity reached")
        def run() -> None:
            try:
                fn()
            finally:
                slots.release()
        try:
            executor.submit(run)
        except BaseException:
            slots.release()
            raise

    def submit(self, message: dict[str, Any]) -> None:
        """Schedule an adapter-validated request without blocking the reader."""
        request_id, method = message.get("id"), message.get("method")
        if (not isinstance(request_id, (int, str)) or isinstance(request_id, bool)
                or method not in {"terminal/create", "terminal/output", "terminal/wait_for_exit", "terminal/kill", "terminal/release", "_kiro/terminal/write"}
                or not isinstance(message.get("params"), dict)):
            raise ValueError("Invalid ACP terminal request")
        request = _Request(message)
        with self._lock:
            if self._closed or self._failed:
                raise RuntimeError("Terminal coordinator is closed")
            if self._early_cancelled.get(id(message)) is message:
                del self._early_cancelled[id(message)]
                return
            if request_id in self._requests:
                raise ValueError("Request ID already outstanding")
            self._requests[request_id] = request
            key = self._terminal_key(message)
            if method == "terminal/release" and key is not None:
                if key in self._releases:
                    request.release_conflict = True
                else:
                    self._releases[key] = request
            if method == "terminal/kill" and key is not None:
                if key in self._kills:
                    request.kill_conflict = True
                else:
                    self._kills[key] = request
            try:
                self._schedule(lambda: self._create(request) if method == "terminal/create" else
                               self._input_create(request) if method == "_kiro/terminal/write" else self._operation(request),
                               wait=method == "terminal/wait_for_exit", release=method == "terminal/release")
            except BaseException:
                del self._requests[request_id]
                if key is not None and self._releases.get(key) is request:
                    del self._releases[key]
                if key is not None and self._kills.get(key) is request:
                    del self._kills[key]
                raise

    @staticmethod
    def _terminal_key(message: dict[str, Any]) -> tuple[str, str] | None:
        params = message.get("params")
        if not isinstance(params, dict):
            return None
        session, terminal = params.get("sessionId"), params.get("terminalId")
        return (session, terminal) if isinstance(session, str) and isinstance(terminal, str) else None

    def _finish(self, request: _Request) -> None:
        with self._lock:
            request_id = request.message["id"]
            if self._requests.get(request_id) is request:
                del self._requests[request_id]
            key = self._terminal_key(request.message)
            if key is not None and self._releases.get(key) is request:
                del self._releases[key]
            if key is not None and self._kills.get(key) is request:
                del self._kills[key]
            self._changed.notify_all()

    def _cancelled(self, request: _Request) -> bool:
        if request.cancelled.is_set():
            return True
        probe = getattr(self.adapter, "terminal_request_cancelled", None)
        if probe is not None and probe(request.message):
            request.cancelled.set()
            return True
        return False

    def _reply(self, request: _Request, *, result: dict | None = None, error: dict | None = None) -> bool:
        if self._cancelled(request):
            return False
        try:
            self.adapter.respond_terminal(request.message["id"], request.message, result=result, error=error)
            return True
        except ValueError:
            # The adapter removes a cancelled request before notifying us.
            # Treat any other rejection as an uncertain protocol failure.
            if self._cancelled(request):
                return False
            self._fail("Terminal response no longer matches its provider request")
        except Exception:
            self._fail("Terminal response delivery is uncertain")
        return False

    def _withdraw(self, request: _Request) -> None:
        try:
            if request.proposal_id is not None:
                self.bridge.withdraw(request.proposal_id)
        except Exception:
            self._fail("Could not confirm terminal proposal withdrawal")

    def _withdraw_input(self, request: _Request) -> None:
        self.bridge.withdraw_input(request.message["params"], request.input_id)
        self.bridge.acknowledge_input(request.message["params"], request.input_id)
        if self._activity is not None:
            self._activity("input_withdrawn", {})

    def _input_create(self, request: _Request) -> None:
        retained = False
        try:
            if self._cancelled(request):
                return
            with self._lock:
                key = self._terminal_key(request.message)
                releasing = key in self._releases
                stopping = key in self._kills
            if releasing:
                self._reply(request, error={"code": -32000, "message": "Terminal is being released"})
                return
            if stopping:
                self._reply(request, error={"code": -32000, "message": "Terminal is being stopped"})
                return
            proposal = self.bridge.propose_input(request.message["params"])
            request.input_id = proposal.input_id
            if proposal.status == "denied":
                self.bridge.acknowledge_input(request.message["params"], proposal.input_id)
                if self._activity is not None:
                    self._activity("input_policy_denied", {})
                self._reply(request, error={"code": -32000, "message": "Terminal input denied by Cof-Ai policy"})
                return
            if self._cancelled(request):
                self._withdraw_input(request)
                return
            if proposal.status == "pending":
                with self._lock:
                    cancelled = self._cancelled(request)
                    if not cancelled:
                        request.phase = "approval"
                        self._changed.notify_all()
                        retained = True
                if cancelled:
                    self._withdraw_input(request)
                elif self._input_approval is None:
                    retained = False
                    self._withdraw_input(request)
                    self._reply(request, error={"code": -32000, "message": "Terminal input review is unavailable"})
                else:
                    try:
                        review = self.bridge.review_input(request.message["params"], proposal.input_id)
                        if not self._cancelled(request):
                            self._input_approval(request.message, proposal, review)
                    except Exception:
                        if self._cancelled(request):
                            return
                        retained = False
                        raise
                    finally:
                        request.approval_published.set()
                return
            if self._activity is not None:
                self._activity("input_policy_approved", {})
            with self._changed:
                request.phase = "delivering"
                self._changed.notify_all()
            self._deliver_input(request)
        except (ValueError, TypeError) as exc:
            if request.input_id is None:
                self._reply(request, error={"code": -32602, "message": str(exc)})
            else:
                self._fail("Terminal input request failed; outcome may be unknown")
        except Exception:
            self._fail("Terminal input request failed; outcome may be unknown")
        finally:
            request.approval_published.set()
            if not retained:
                self._finish(request)

    def review_input(self, message: dict[str, Any]) -> str:
        """Called off the UI thread for the exact pending request."""
        with self._lock:
            request = self._requests.get(message.get("id"))
            if (request is None or request.message is not message or request.phase != "approval"
                    or message.get("method") != "_kiro/terminal/write" or self._cancelled(request)
                    or self._closed or self._failed):
                raise ValueError("Terminal input approval is no longer pending")
            input_id = request.input_id
        return self.bridge.review_input(message["params"], input_id)

    def _deliver_input(self, request: _Request) -> None:
        if self._cancelled(request):
            self._withdraw_input(request)
            return
        state = self.bridge.send_input(request.message["params"], request.input_id)
        deadline = time.monotonic() + 10
        while state == "queued":
            if time.monotonic() >= deadline:
                raise RuntimeError("Terminal input delivery was not confirmed")
            time.sleep(0.02)
            state = self.bridge.input_status(request.message["params"], request.input_id)
        if state != "pipe_written":
            raise RuntimeError("Terminal input delivery outcome is unknown")
        self.bridge.acknowledge_input(request.message["params"], request.input_id)
        if self._activity is not None:
            self._activity("input_pipe_written", {})
        self._reply(request, result={})

    def _release_started(self, request: _Request) -> None:
        try:
            self.bridge.release({"sessionId": request.message["params"]["sessionId"],
                                 "terminalId": request.terminal_id})
        except Exception:
            self._fail("Could not confirm cancelled terminal cleanup")

    def _create(self, request: _Request) -> None:
        retained = False
        try:
            if self._cancelled(request):
                return
            proposal = self.bridge.propose(request.message["params"])
            request.proposal_id = proposal.proposal_id
            if proposal.status == "denied":
                if self._activity is not None:
                    self._activity("policy_denied", {})
                self._reply(request, error={"code": -32000, "message": "Command denied by Cof-Ai policy"})
                return
            if self._cancelled(request):
                self._withdraw(request)
                return
            if proposal.status == "pending":
                with self._lock:
                    cancelled = self._cancelled(request)
                    if not cancelled:
                        request.phase = "approval"
                        retained = True
                if cancelled:
                    self._withdraw(request)
                else:
                    try:
                        self._approval(request.message, proposal)
                    except Exception as exc:
                        retained = False
                        raise RuntimeError("Could not publish terminal approval") from exc
                    return  # Retain until decide or cancellation.
            else:
                if self._activity is not None:
                    self._activity("policy_approved", {})
                self._launch(request)
        except (ValueError, TypeError) as exc:
            if not self._cancelled(request) and self._rejected is not None:
                try:
                    self._rejected()
                except Exception:
                    self._fail("Could not publish terminal rejection")
                    return
            self._reply(request, error={"code": -32602, "message": str(exc)})
        except TransportError:
            self._fail("Terminal backend response is uncertain")
        except Exception:
            self._fail("Terminal request failed; command outcome may be unknown")
        finally:
            if not retained:
                self._finish(request)

    def decide(self, message: dict[str, Any], *, allow: bool) -> None:
        if type(allow) is not bool:
            raise ValueError("An explicit approval decision is required")
        with self._lock:
            request = self._requests.get(message.get("id"))
            if (request is None or request.message is not message or request.phase != "approval"
                    or self._cancelled(request) or self._closed or self._failed):
                raise ValueError("Terminal approval is no longer pending")
            request.phase = "deciding"
            try:
                self._schedule(lambda: self._decide(request, allow))
            except BaseException:
                request.phase = "approval"
                raise

    def _decide(self, request: _Request, allow: bool) -> None:
        try:
            if request.message.get("method") == "_kiro/terminal/write":
                self._decide_input(request, allow)
                return
            if self._cancelled(request):
                self._withdraw(request)
            else:
                self.bridge.decide(request.proposal_id, allow=allow)
                if self._activity is not None:
                    self._activity("user_approved" if allow else "user_denied", {})
                if not allow:
                    self._reply(request, error={"code": -32000, "message": "Command denied by user"})
                elif self._cancelled(request):
                    self._withdraw(request)
                else:
                    self._launch(request)
        except Exception:
            self._fail("Terminal approval outcome is uncertain")
        finally:
            self._finish(request)

    def _decide_input(self, request: _Request, allow: bool) -> None:
        if self._cancelled(request):
            self._withdraw_input(request)
            return
        self.bridge.decide_input(request.message["params"], request.input_id, allow=allow)
        if self._activity is not None:
            self._activity("input_user_approved" if allow else "input_user_denied", {})
        if not allow:
            self.bridge.acknowledge_input(request.message["params"], request.input_id)
            self._reply(request, error={"code": -32000, "message": "Terminal input denied by user"})
        elif self._cancelled(request):
            self._withdraw_input(request)
        else:
            self._deliver_input(request)

    def _launch(self, request: _Request) -> None:
        if self._cancelled(request):
            self._withdraw(request)
            return
        try:
            request.terminal_id = self.bridge.start(request.proposal_id)
        except Exception as exc:
            raise RuntimeError("Terminal launch outcome is uncertain") from exc
        if self._activity is not None:
            self._activity("launch_requested", {})
        if self._cancelled(request) or not self._reply(request, result={"terminalId": request.terminal_id}):
            self._release_started(request)

    def _operation(self, request: _Request) -> None:
        method = request.message["method"]
        try:
            if self._cancelled(request):
                return
            params = request.message["params"]
            if method == "terminal/output":
                result = self.bridge.output(params)
            elif method == "terminal/wait_for_exit":
                result = self.bridge.wait_for_exit(params)
                if self._activity is not None:
                    metadata = result.get("_meta", {}).get("cofai", {})
                    outcome = metadata.get("outcome") if isinstance(metadata, dict) else None
                    if outcome in {"cancelled", "timed_out"}:
                        self._activity(outcome, {})
                    elif type(result.get("exitCode")) is int:
                        self._activity("exited", {"exit_code": result["exitCode"]})
            elif method == "terminal/kill":
                if request.kill_conflict:
                    self._reply(request, error={"code": -32000, "message": "Terminal stop is already in progress"})
                    return
                self._invalidate_input_approvals(request)
                self.bridge.kill(params)
                result = {}
            else:
                if request.release_conflict:
                    self._reply(request, error={"code": -32000, "message": "Terminal release is already in progress"})
                    return
                self._wait_for_input_cleanup(request)
                self.bridge.release(params)
                result = {}
            self._reply(request, result=result)
        except TerminalStartFailed:
            if self._activity is not None:
                self._activity("start_failed", {})
            self._reply(request, error={"code": -32000, "message": "Terminal command failed to start"})
        except (ValueError, TypeError) as exc:
            self._reply(request, error={"code": -32602, "message": str(exc)})
        except Exception:
            # A cancelled wait can finish after the request is cancelled;
            # it must not emit a reply or imply the process exited normally.
            if method in ("terminal/kill", "terminal/release") or not self._cancelled(request):
                self._fail("Terminal operation outcome is uncertain")
        finally:
            self._finish(request)

    def _invalidate_input_approvals(self, kill: _Request) -> None:
        key = self._terminal_key(kill.message)
        if key is None:
            return
        deadline = time.monotonic() + 10
        while True:
            with self._changed:
                matching = [item for item in self._requests.values()
                            if item.message.get("method") == "_kiro/terminal/write"
                            and self._terminal_key(item.message) == key]
                if any(item.phase in {"queued", "withdrawing", "invalidating"} for item in matching):
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or self._closed or self._failed:
                        raise RuntimeError("Terminal input cleanup could not be confirmed")
                    self._changed.wait(remaining)
                    continue
                candidates = [item for item in matching if item.phase == "approval"]
                if not candidates:
                    return
                item = candidates[0]
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not item.approval_published.wait(remaining):
                raise RuntimeError("Terminal input approval cleanup could not be confirmed")
            with self._lock:
                if self._requests.get(item.message.get("id")) is not item or item.phase != "approval":
                    continue
                item.phase = "invalidating"
            try:
                self._withdraw_input(item)
                if self._input_invalidated is not None:
                    self._input_invalidated(item.message)
                self._reply(item, error={"code": -32000, "message": "Terminal input withdrawn because the terminal was stopped"})
            finally:
                self._finish(item)

    def _wait_for_input_cleanup(self, release: _Request) -> None:
        key = self._terminal_key(release.message)
        if key is None:
            return
        deadline = time.monotonic() + 10
        with self._changed:
            while True:
                inputs = [item for item in self._requests.values()
                          if item is not release and item.message.get("method") == "_kiro/terminal/write"
                          and self._terminal_key(item.message) == key]
                if not inputs:
                    return
                if any(item.phase == "approval" and not self._cancelled(item) for item in inputs):
                    raise ValueError("Resolve pending terminal input approval before release")
                remaining = deadline - time.monotonic()
                if self._closed or self._failed or remaining <= 0:
                    raise RuntimeError("Terminal input cleanup could not be confirmed")
                self._changed.wait(remaining)

    def cancel(self, message: dict[str, Any]) -> bool:
        """Cancel the exact outstanding request, not a reused numeric ID."""
        failed = False
        with self._lock:
            request = self._requests.get(message.get("id"))
            if request is None:
                if len(self._early_cancelled) >= 64 and id(message) not in self._early_cancelled:
                    failed = True
                else:
                    self._early_cancelled[id(message)] = message
            elif request.message is not message:
                return False
            if request is None:
                pass
            else:
                request.cancelled.set()
                if request.phase == "approval":
                    request.phase = "withdrawing"
                    try:
                        self._schedule(lambda: self._cancel_pending(request))
                    except Exception:
                        failed = True
        if failed:
            self._fail("Cannot schedule terminal cancellation cleanup")
        return True

    def _cancel_pending(self, request: _Request) -> None:
        try:
            if request.message.get("method") == "_kiro/terminal/write":
                self._withdraw_input(request)
            else:
                self._withdraw(request)
        except Exception:
            self._fail("Could not confirm terminal input withdrawal")
        finally:
            self._finish(request)

    def close(self) -> None:
        """Stop accepting work; the owner must also close the backend process."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._early_cancelled.clear()
            for request in self._requests.values():
                request.cancelled.set()
            self._changed.notify_all()
        self.bridge.close()
        self._workers.shutdown(wait=False, cancel_futures=True)
        self._waiters.shutdown(wait=False, cancel_futures=True)
        self._releasers.shutdown(wait=False, cancel_futures=True)
