"""Provider callback coordination without starting an AI provider."""
import threading
import unittest
import os
import sys
import tempfile
import time
from pathlib import Path

from companion_cli.hub.acp_terminal import AcpTerminalBridge, InputProposal, TerminalProposal
from companion_cli.hub.acp_terminal_coordinator import AcpTerminalCoordinator
from companion_cli.hub.rust_command_backend import RustCommandBackend
from companion_cli.hub.transport import TransportError


class Bridge:
    def __init__(self, mode="pending"):
        self.mode = mode
        self.calls = []
        self.entered = threading.Event()
        self.resume = threading.Event()
        self.block = None
        self.waiting = threading.Event()
        self.finish_wait = threading.Event()

    def propose(self, params):
        self.calls.append("propose")
        if self.block == "propose":
            self.entered.set()
            if not self.resume.wait(3):
                raise RuntimeError("test timeout")
        return TerminalProposal(1, self.mode, ("program",), ".", 1024)

    def decide(self, proposal_id, *, allow):
        self.calls.append(("decide", allow))
        if self.block == "decide":
            self.entered.set()
            if not self.resume.wait(3):
                raise RuntimeError("test timeout")

    def withdraw(self, proposal_id):
        self.calls.append("withdraw")

    def start(self, proposal_id):
        self.calls.append("start")
        if self.block == "start":
            self.entered.set()
            if not self.resume.wait(3):
                raise RuntimeError("test timeout")
        return "1"

    def output(self, params):
        return {"output": "test", "truncated": False, "exitStatus": None}

    def wait_for_exit(self, params):
        self.waiting.set()
        if not self.finish_wait.wait(3):
            raise RuntimeError("test timeout")
        return {"exitCode": 0}

    def kill(self, params):
        self.calls.append("kill")
        self.finish_wait.set()

    def release(self, params):
        self.calls.append("release")

    def close(self):
        self.resume.set()
        self.finish_wait.set()


class Adapter:
    def __init__(self):
        self.replies = []
        self.event = threading.Event()
        self.fail = False
        self.cancelled = None

    def terminal_request_cancelled(self, request):
        return self.cancelled is request

    def respond_terminal(self, request_id, request, *, result=None, error=None):
        if self.cancelled is request:
            raise ValueError("cancelled")
        if self.fail:
            raise TransportError("reply lost")
        self.replies.append((request, result, error))
        self.event.set()


class InputBridge(Bridge):
    def propose_input(self, params):
        self.calls.append("input_propose")
        return InputProposal(9, self.mode, len(params["input"].encode()))
    def review_input(self, params, input_id):
        self.calls.append("input_review")
        return r"secret\n"
    def decide_input(self, params, input_id, *, allow):
        self.calls.append(("input_decide", allow))
    def send_input(self, params, input_id):
        self.calls.append("input_send")
        return "queued"
    def input_status(self, params, input_id):
        self.calls.append("input_status")
        return "pipe_written"
    def withdraw_input(self, params, input_id):
        self.calls.append("input_withdraw")
    def acknowledge_input(self, params, input_id):
        self.calls.append("input_ack")


def request(request_id=1, method="terminal/create"):
    return {"id": request_id, "method": method, "params": {"sessionId": "s", "command": "program", "terminalId": "1"}}


class CoordinatorTests(unittest.TestCase):
    def setUp(self):
        self.bridge, self.adapter = Bridge(), Adapter()
        self.approvals, self.fatals = [], []
        self.approval_event, self.fatal_event = threading.Event(), threading.Event()
        def approve(message, proposal):
            self.approvals.append((message, proposal))
            self.approval_event.set()
        def fatal(reason):
            self.fatals.append(reason)
            self.fatal_event.set()
        self.coordinator = AcpTerminalCoordinator(self.bridge, self.adapter, approve, fatal, workers=1, wait_workers=1)
        self.addCleanup(self.coordinator.close)

    def test_uncertain_release_fails_session_without_success_reply(self):
        def uncertain(_params):
            raise RuntimeError("Terminal outcome is unknown")
        self.bridge.release = uncertain
        self.coordinator.submit(request(8, "terminal/release"))
        self.assertTrue(self.fatal_event.wait(3))
        self.assertEqual(self.fatals, ["Terminal operation outcome is uncertain"])
        self.assertEqual(self.adapter.replies, [])

    def test_approval_requires_exact_request_and_runs_once(self):
        message = request()
        self.coordinator.submit(message)
        self.assertTrue(self.approval_event.wait(3))
        with self.assertRaises(ValueError):
            self.coordinator.decide(dict(message), allow=True)
        self.assertEqual(self.bridge.calls, ["propose"])
        self.coordinator.decide(message, allow=True)
        self.assertTrue(self.adapter.event.wait(3))
        self.assertEqual(self.bridge.calls, ["propose", ("decide", True), "start"])
        self.assertEqual(self.adapter.replies[0][1], {"terminalId": "1"})
        with self.assertRaises(ValueError):
            self.coordinator.decide(message, allow=True)
        self.assertFalse(self.fatals)

    def test_input_requires_exact_review_and_reports_only_confirmed_write(self):
        bridge, adapter = InputBridge(), Adapter()
        seen, ready = [], threading.Event()
        coordinator = AcpTerminalCoordinator(bridge, adapter, lambda *_: None, self.fatals.append,
            input_approval=lambda message, proposal, review: (seen.append((message, proposal)), ready.set()))
        self.addCleanup(coordinator.close)
        message = {"id": 12, "method": "_kiro/terminal/write", "params": {"sessionId": "s", "terminalId": "1", "input": "secret\n"}}
        coordinator.submit(message)
        self.assertTrue(ready.wait(3))
        self.assertEqual(seen[0][1].byte_count, 7)
        self.assertNotIn("secret", repr(seen[0][1]))
        with self.assertRaises(ValueError):
            coordinator.review_input(dict(message))
        self.assertEqual(coordinator.review_input(message), r"secret\n")
        coordinator.decide(message, allow=True)
        self.assertTrue(adapter.event.wait(3))
        self.assertEqual(bridge.calls, ["input_propose", "input_review", "input_review", ("input_decide", True), "input_send", "input_status", "input_ack"])
        self.assertEqual(adapter.replies[0][1], {})
        self.assertFalse(self.fatals)

    def test_input_cancellation_withdraws_exact_request_before_delivery(self):
        bridge, adapter = InputBridge(), Adapter()
        ready = threading.Event()
        coordinator = AcpTerminalCoordinator(bridge, adapter, lambda *_: None, self.fatals.append,
            input_approval=lambda *_: ready.set())
        self.addCleanup(coordinator.close)
        message = {"id": 12, "method": "_kiro/terminal/write", "params": {"sessionId": "s", "terminalId": "1", "input": "secret"}}
        coordinator.submit(message)
        self.assertTrue(ready.wait(3))
        self.assertFalse(coordinator.cancel(dict(message)))
        self.assertTrue(coordinator.cancel(message))
        coordinator._workers.shutdown(wait=True)
        self.assertEqual(bridge.calls, ["input_propose", "input_review", "input_withdraw", "input_ack"])
        self.assertFalse(adapter.replies)
        self.assertFalse(self.fatals)

    def test_terminal_release_waits_for_cancelled_input_withdrawal(self):
        bridge, adapter = InputBridge(), Adapter()
        ready, entered, release = threading.Event(), threading.Event(), threading.Event()
        def slow_withdraw(params, input_id):
            bridge.calls.append("input_withdraw")
            entered.set()
            if not release.wait(3):
                raise RuntimeError("test timeout")
        bridge.withdraw_input = slow_withdraw
        coordinator = AcpTerminalCoordinator(bridge, adapter, lambda *_: None, self.fatals.append,
            input_approval=lambda *_: ready.set())
        self.addCleanup(coordinator.close)
        message = {"id": 12, "method": "_kiro/terminal/write", "params": {"sessionId": "s", "terminalId": "1", "input": "secret"}}
        coordinator.submit(message)
        self.assertTrue(ready.wait(3))
        self.assertTrue(coordinator.cancel(message))
        self.assertTrue(entered.wait(3))
        release_request = request(13, "terminal/release")
        coordinator.submit(release_request)
        self.assertFalse(adapter.event.wait(0.15))
        self.assertNotIn("release", bridge.calls)
        release.set()
        self.assertTrue(adapter.event.wait(3))
        self.assertEqual(bridge.calls[-2:], ["input_ack", "release"])
        self.assertEqual(adapter.replies[0][1], {})
        self.assertFalse(self.fatals)

    def test_new_input_is_rejected_once_terminal_release_is_queued(self):
        bridge, adapter = InputBridge(), Adapter()
        ready, entered, resume = threading.Event(), threading.Event(), threading.Event()
        def slow_withdraw(params, input_id):
            bridge.calls.append("input_withdraw")
            entered.set()
            if not resume.wait(3):
                raise RuntimeError("test timeout")
        bridge.withdraw_input = slow_withdraw
        coordinator = AcpTerminalCoordinator(bridge, adapter, lambda *_: None, self.fatals.append,
            input_approval=lambda *_: ready.set())
        self.addCleanup(coordinator.close)
        first = {"id": 12, "method": "_kiro/terminal/write", "params": {"sessionId": "s", "terminalId": "1", "input": "first"}}
        coordinator.submit(first)
        self.assertTrue(ready.wait(3))
        coordinator.cancel(first)
        self.assertTrue(entered.wait(3))
        coordinator.submit(request(13, "terminal/release"))
        second = {"id": 14, "method": "_kiro/terminal/write", "params": {"sessionId": "s", "terminalId": "1", "input": "second"}}
        coordinator.submit(second)
        self.assertTrue(adapter.event.wait(3))
        self.assertIs(adapter.replies[0][0], second)
        self.assertEqual(adapter.replies[0][2]["code"], -32000)
        self.assertEqual(bridge.calls.count("input_propose"), 1)
        resume.set()
        coordinator._releasers.shutdown(wait=True)
        self.assertEqual(bridge.calls[-2:], ["input_ack", "release"])
        self.assertFalse(self.fatals)

    def test_release_with_pending_input_returns_recoverable_error(self):
        bridge, adapter = InputBridge(), Adapter()
        ready = threading.Event()
        coordinator = AcpTerminalCoordinator(bridge, adapter, lambda *_: None, self.fatals.append,
            input_approval=lambda *_: ready.set())
        self.addCleanup(coordinator.close)
        message = {"id": 12, "method": "_kiro/terminal/write", "params": {"sessionId": "s", "terminalId": "1", "input": "secret"}}
        coordinator.submit(message)
        self.assertTrue(ready.wait(3))
        release_request = request(13, "terminal/release")
        coordinator.submit(release_request)
        self.assertTrue(adapter.event.wait(3))
        self.assertIs(adapter.replies[0][0], release_request)
        self.assertIn("Resolve pending terminal input approval", adapter.replies[0][2]["message"])
        self.assertNotIn("release", bridge.calls)
        self.assertFalse(self.fatals)
        adapter.event.clear()
        coordinator.decide(message, allow=False)
        self.assertTrue(adapter.event.wait(3))
        self.assertEqual(bridge.calls[-2:], [("input_decide", False), "input_ack"])
        self.assertEqual(adapter.replies[-1][2]["code"], -32000)
        self.assertFalse(self.fatals)

    def test_kill_with_pending_input_withdraws_before_stopping(self):
        bridge, adapter = InputBridge(), Adapter()
        ready, invalidated = threading.Event(), []
        coordinator = AcpTerminalCoordinator(bridge, adapter, lambda *_: None, self.fatals.append,
            input_approval=lambda *_: ready.set(), input_invalidated=invalidated.append)
        self.addCleanup(coordinator.close)
        message = {"id": 12, "method": "_kiro/terminal/write", "params": {"sessionId": "s", "terminalId": "1", "input": "secret"}}
        coordinator.submit(message)
        self.assertTrue(ready.wait(3))
        kill = request(13, "terminal/kill")
        coordinator.submit(kill)
        deadline = time.monotonic() + 3
        while len(adapter.replies) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(len(adapter.replies), 2)
        self.assertIs(adapter.replies[0][0], message)
        self.assertIn("withdrawn", adapter.replies[0][2]["message"])
        self.assertIs(adapter.replies[1][0], kill)
        self.assertEqual(adapter.replies[1][1], {})
        self.assertEqual(invalidated, [message])
        self.assertEqual(bridge.calls[-3:], ["input_withdraw", "input_ack", "kill"])
        self.assertFalse(self.fatals)

    def test_duplicate_release_is_rejected_without_removing_first_reservation(self):
        bridge, adapter = InputBridge(), Adapter()
        entered, resume = threading.Event(), threading.Event()
        def slow_release(params):
            bridge.calls.append("release")
            entered.set()
            if not resume.wait(3):
                raise RuntimeError("test timeout")
        bridge.release = slow_release
        coordinator = AcpTerminalCoordinator(bridge, adapter, lambda *_: None, self.fatals.append)
        self.addCleanup(coordinator.close)
        coordinator.submit(request(13, "terminal/release"))
        self.assertTrue(entered.wait(3))
        duplicate = request(14, "terminal/release")
        coordinator.submit(duplicate)
        self.assertTrue(adapter.event.wait(3))
        self.assertEqual(adapter.replies[0][2]["message"], "Terminal release is already in progress")
        adapter.event.clear()
        write = {"id": 15, "method": "_kiro/terminal/write", "params": {"sessionId": "s", "terminalId": "1", "input": "secret"}}
        coordinator.submit(write)
        self.assertTrue(adapter.event.wait(3))
        self.assertEqual(adapter.replies[1][2]["message"], "Terminal is being released")
        self.assertNotIn("input_propose", bridge.calls)
        resume.set()
        coordinator._releasers.shutdown(wait=True)
        self.assertEqual(bridge.calls.count("release"), 1)
        self.assertFalse(self.fatals)

    def test_kill_waits_for_input_approval_publication(self):
        bridge, adapter = InputBridge(), Adapter()
        entered, resume = threading.Event(), threading.Event()
        def publish(*_):
            entered.set()
            if not resume.wait(3):
                raise RuntimeError("test timeout")
        coordinator = AcpTerminalCoordinator(bridge, adapter, lambda *_: None, self.fatals.append,
                                              input_approval=publish)
        self.addCleanup(coordinator.close)
        message = {"id": 12, "method": "_kiro/terminal/write", "params": {"sessionId": "s", "terminalId": "1", "input": "secret"}}
        coordinator.submit(message)
        self.assertTrue(entered.wait(3))
        coordinator.submit(request(13, "terminal/kill"))
        self.assertFalse(adapter.event.wait(0.1))
        self.assertNotIn("kill", bridge.calls)
        resume.set()
        deadline = time.monotonic() + 3
        while len(adapter.replies) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(bridge.calls[-3:], ["input_withdraw", "input_ack", "kill"])
        self.assertEqual(len(adapter.replies), 2)
        self.assertFalse(self.fatals)

    def test_new_input_and_duplicate_kill_are_rejected_while_stopping(self):
        bridge, adapter = InputBridge(), Adapter()
        entered, resume = threading.Event(), threading.Event()
        def slow_kill(params):
            bridge.calls.append("kill")
            entered.set()
            if not resume.wait(3):
                raise RuntimeError("test timeout")
        bridge.kill = slow_kill
        coordinator = AcpTerminalCoordinator(bridge, adapter, lambda *_: None, self.fatals.append)
        self.addCleanup(coordinator.close)
        coordinator.submit(request(13, "terminal/kill"))
        self.assertTrue(entered.wait(3))
        duplicate = request(14, "terminal/kill")
        coordinator.submit(duplicate)
        self.assertTrue(adapter.event.wait(3))
        self.assertEqual(adapter.replies[0][2]["message"], "Terminal stop is already in progress")
        adapter.event.clear()
        write = {"id": 15, "method": "_kiro/terminal/write", "params": {"sessionId": "s", "terminalId": "1", "input": "secret"}}
        coordinator.submit(write)
        self.assertTrue(adapter.event.wait(3))
        self.assertEqual(adapter.replies[1][2]["message"], "Terminal is being stopped")
        self.assertNotIn("input_propose", bridge.calls)
        resume.set()
        coordinator._workers.shutdown(wait=True)
        self.assertEqual(bridge.calls.count("kill"), 1)
        self.assertFalse(self.fatals)

    def test_cancel_after_input_send_does_not_replay_or_reply(self):
        bridge, adapter = InputBridge("approved"), Adapter()
        entered, release = threading.Event(), threading.Event()
        def delayed_status(params, input_id):
            bridge.calls.append("input_status")
            entered.set()
            self.assertTrue(release.wait(3))
            return "pipe_written"
        bridge.input_status = delayed_status
        coordinator = AcpTerminalCoordinator(bridge, adapter, lambda *_: None, self.fatals.append)
        self.addCleanup(coordinator.close)
        message = {"id": 12, "method": "_kiro/terminal/write", "params": {"sessionId": "s", "terminalId": "1", "input": "secret"}}
        coordinator.submit(message)
        self.assertTrue(entered.wait(3))
        self.assertTrue(coordinator.cancel(message))
        release.set()
        coordinator._workers.shutdown(wait=True)
        self.assertEqual(bridge.calls, ["input_propose", "input_send", "input_status", "input_ack"])
        self.assertFalse(adapter.replies)
        self.assertFalse(self.fatals)

    def test_denied_input_never_reaches_pipe(self):
        bridge, adapter = InputBridge("denied"), Adapter()
        coordinator = AcpTerminalCoordinator(bridge, adapter, lambda *_: None, self.fatals.append)
        self.addCleanup(coordinator.close)
        message = {"id": 12, "method": "_kiro/terminal/write", "params": {"sessionId": "s", "terminalId": "1", "input": "secret"}}
        coordinator.submit(message)
        self.assertTrue(adapter.event.wait(3))
        self.assertEqual(bridge.calls, ["input_propose", "input_ack"])
        self.assertEqual(adapter.replies[0][2]["code"], -32000)
        self.assertFalse(self.fatals)

    def test_unconfirmed_input_delivery_fails_session_without_success_reply(self):
        bridge, adapter = InputBridge("approved"), Adapter()
        failed = threading.Event()
        bridge.input_status = lambda *_: "unknown"
        coordinator = AcpTerminalCoordinator(bridge, adapter, lambda *_: None, lambda _: failed.set())
        self.addCleanup(coordinator.close)
        message = {"id": 12, "method": "_kiro/terminal/write", "params": {"sessionId": "s", "terminalId": "1", "input": "secret"}}
        coordinator.submit(message)
        self.assertTrue(failed.wait(3))
        self.assertFalse(adapter.replies)
        self.assertNotIn("input_ack", bridge.calls)

    def test_uncertain_input_proposal_fails_without_retry_or_provider_success(self):
        bridge, adapter = InputBridge(), Adapter()
        failed = threading.Event()
        approvals = []
        def invalid_result(_params):
            bridge.calls.append("input_propose")
            raise TransportError("Invalid Rust input proposal result; outcome may be unknown")
        bridge.propose_input = invalid_result
        coordinator = AcpTerminalCoordinator(bridge, adapter, lambda *_: None, lambda _: failed.set(),
                                             input_approval=lambda *args: approvals.append(args))
        self.addCleanup(coordinator.close)
        message = {"id": 12, "method": "_kiro/terminal/write",
                   "params": {"sessionId": "s", "terminalId": "1", "input": "secret"}}
        coordinator.submit(message)
        self.assertTrue(failed.wait(3))
        self.assertEqual(bridge.calls, ["input_propose"])
        self.assertFalse(approvals)
        self.assertFalse(adapter.replies)

    def test_cancel_while_proposal_is_being_validated_withdraws(self):
        self.bridge.block = "propose"
        message = request()
        self.coordinator.submit(message)
        self.assertTrue(self.bridge.entered.wait(3))
        self.assertFalse(self.coordinator.cancel(dict(message)))
        self.assertTrue(self.coordinator.cancel(message))
        self.bridge.resume.set()
        self.coordinator._workers.shutdown(wait=True)
        self.assertEqual(self.bridge.calls, ["propose", "withdraw"])
        self.assertFalse(self.adapter.replies)
        self.assertFalse(self.approvals)

    def test_cancel_before_submit_does_not_affect_a_new_request_using_same_id(self):
        cancelled, replacement = request(), request()
        self.assertTrue(self.coordinator.cancel(cancelled))
        self.coordinator.submit(cancelled)
        self.coordinator.submit(replacement)
        self.assertTrue(self.approval_event.wait(3))
        self.assertIs(self.approvals[0][0], replacement)
        self.assertEqual(self.bridge.calls, ["propose"])
        self.assertFalse(self.coordinator.cancel(cancelled))
        self.assertTrue(self.coordinator.cancel(replacement))
        self.coordinator._workers.shutdown(wait=True)
        self.assertEqual(self.bridge.calls, ["propose", "withdraw"])

    def test_worker_capacity_rejects_excess_without_launching_it(self):
        coordinator = AcpTerminalCoordinator(self.bridge, self.adapter, lambda *_: None, self.fatals.append,
                                             workers=1, capacity=1)
        self.addCleanup(coordinator.close)
        self.bridge.block = "propose"
        first, second = request(1), request(2)
        coordinator.submit(first)
        self.assertTrue(self.bridge.entered.wait(3))
        with self.assertRaisesRegex(RuntimeError, "capacity"):
            coordinator.submit(second)
        coordinator.cancel(first)
        self.bridge.resume.set()
        coordinator._workers.shutdown(wait=True)
        self.assertEqual(self.bridge.calls, ["propose", "withdraw"])

    def test_broken_approval_callback_fails_closed(self):
        def bad_approval(*_):
            raise ValueError("callback failed")
        coordinator = AcpTerminalCoordinator(self.bridge, self.adapter, bad_approval,
                                             lambda reason: self.fatal_event.set())
        self.addCleanup(coordinator.close)
        coordinator.submit(request())
        self.assertTrue(self.fatal_event.wait(3))
        coordinator._workers.shutdown(wait=True)
        self.assertFalse(coordinator._requests)
        self.assertFalse(self.adapter.replies)

    def test_cancel_during_launch_releases_started_process(self):
        self.bridge.mode, self.bridge.block = "approved", "start"
        message = request()
        self.coordinator.submit(message)
        self.assertTrue(self.bridge.entered.wait(3))
        self.assertTrue(self.coordinator.cancel(message))
        self.bridge.resume.set()
        self.coordinator._workers.shutdown(wait=True)
        self.assertEqual(self.bridge.calls, ["propose", "start", "release"])
        self.assertFalse(self.adapter.replies)
        self.assertFalse(self.fatals)

    def test_cancelling_pending_approval_withdraws_and_blocks_decision(self):
        message = request()
        self.coordinator.submit(message)
        self.assertTrue(self.approval_event.wait(3))
        self.assertTrue(self.coordinator.cancel(message))
        with self.assertRaises(ValueError):
            self.coordinator.decide(message, allow=True)
        self.coordinator._workers.shutdown(wait=True)
        self.assertEqual(self.bridge.calls, ["propose", "withdraw"])

    def test_cancel_during_decision_withdraws_before_start(self):
        self.bridge.block = "decide"
        message = request()
        self.coordinator.submit(message)
        self.assertTrue(self.approval_event.wait(3))
        self.coordinator.decide(message, allow=True)
        self.assertTrue(self.bridge.entered.wait(3))
        self.assertTrue(self.coordinator.cancel(message))
        self.bridge.resume.set()
        self.coordinator._workers.shutdown(wait=True)
        self.assertEqual(self.bridge.calls, ["propose", ("decide", True), "withdraw"])
        self.assertFalse(self.adapter.replies)
        self.assertFalse(self.fatals)

    def test_wait_does_not_block_kill(self):
        self.coordinator.submit(request(1, "terminal/wait_for_exit"))
        self.assertTrue(self.bridge.waiting.wait(3))
        self.coordinator.submit(request(2, "terminal/kill"))
        self.coordinator._workers.shutdown(wait=True)
        self.coordinator._waiters.shutdown(wait=True)
        self.assertIn("kill", self.bridge.calls)
        self.assertEqual(len(self.adapter.replies), 2)

    def test_uncertain_create_reply_fails_session_and_cleans_terminal(self):
        self.bridge.mode = "approved"
        self.adapter.fail = True
        self.coordinator.submit(request())
        self.assertTrue(self.fatal_event.wait(3))
        self.coordinator._workers.shutdown(wait=True)
        self.assertEqual(self.bridge.calls, ["propose", "start", "release"])
        self.assertEqual(len(self.fatals), 1)

    def test_adapter_cancellation_before_notification_releases_started_terminal(self):
        self.bridge.mode, self.bridge.block = "approved", "start"
        message = request()
        self.coordinator.submit(message)
        self.assertTrue(self.bridge.entered.wait(3))
        self.adapter.cancelled = message
        self.bridge.resume.set()
        self.coordinator._workers.shutdown(wait=True)
        self.assertEqual(self.bridge.calls, ["propose", "start", "release"])
        self.assertFalse(self.fatals)
        self.assertFalse(self.adapter.replies)

    def test_adapter_cancellation_before_notification_prevents_launch(self):
        self.bridge.mode, self.bridge.block = "approved", "propose"
        message = request()
        self.coordinator.submit(message)
        self.assertTrue(self.bridge.entered.wait(3))
        self.adapter.cancelled = message
        self.bridge.resume.set()
        self.coordinator._workers.shutdown(wait=True)
        self.assertEqual(self.bridge.calls, ["propose", "withdraw"])
        self.assertFalse(self.adapter.replies)
        self.assertFalse(self.fatals)


@unittest.skipUnless(os.name == "nt" and os.environ.get("COFAI_RUST_BACKEND_TEST"),
                     "Windows Rust backend executable not configured")
class RealBackendCoordinatorTests(unittest.TestCase):
    def test_pending_input_release_is_recoverable_with_real_backend(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            backend = RustCommandBackend(Path(os.environ["COFAI_RUST_BACKEND_TEST"]), root)
            backend.start()
            backend.open_session("engineer")
            bridge = AcpTerminalBridge(backend, "engineer", "s", root, input_pipe=True)
            adapter, approval = Adapter(), threading.Event()
            fatals = []
            coordinator = AcpTerminalCoordinator(bridge, adapter, lambda *_: None, fatals.append,
                                                   input_approval=lambda *_: approval.set())
            try:
                command = bridge.propose({"sessionId": "s", "command": sys.executable,
                                          "args": ["-u", "-c", "import time; time.sleep(10)"]})
                bridge.decide(command.proposal_id, allow=True)
                terminal = bridge.start(command.proposal_id)
                params = {"sessionId": "s", "terminalId": terminal}
                input_request = {"id": 20, "method": "_kiro/terminal/write", "params": {**params, "input": "test\n"}}
                coordinator.submit(input_request)
                self.assertTrue(approval.wait(5))
                first = {"id": 21, "method": "terminal/release", "params": params}
                coordinator.submit(first)
                self.assertTrue(adapter.event.wait(5))
                self.assertIn("Resolve pending", adapter.replies[-1][2]["message"])
                adapter.event.clear()
                coordinator.decide(input_request, allow=False)
                self.assertTrue(adapter.event.wait(5))
                self.assertEqual(adapter.replies[-1][2]["code"], -32000)
                deadline = time.monotonic() + 5
                while coordinator._requests:
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(0.01)
                adapter.event.clear()
                second = {"id": 22, "method": "terminal/release", "params": params}
                coordinator.submit(second)
                self.assertTrue(adapter.event.wait(5))
                self.assertEqual(adapter.replies[-1][1], {})
                self.assertFalse(fatals)
            finally:
                coordinator.close()
                backend.close()

    def test_real_pipe_write_waits_for_review_and_replies_after_acceptance(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            backend = RustCommandBackend(Path(os.environ["COFAI_RUST_BACKEND_TEST"]), root)
            backend.start()
            backend.open_session("engineer")
            bridge = AcpTerminalBridge(backend, "engineer", "s", root, input_pipe=True)
            adapter, approval = Adapter(), threading.Event()
            fatals = []
            coordinator = AcpTerminalCoordinator(bridge, adapter, lambda *_: None, fatals.append,
                                                   input_approval=lambda *_: approval.set())
            try:
                command = bridge.propose({"sessionId": "s", "command": sys.executable,
                    "args": ["-u", "-c", "import sys; print('accepted' if sys.stdin.readline()=='test\\n' else 'bad',flush=True)"]})
                bridge.decide(command.proposal_id, allow=True)
                terminal = bridge.start(command.proposal_id)
                deadline = time.monotonic() + 8
                while backend.command_status("engineer", command.proposal_id)["state"] != "running":
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(0.02)
                message = {"id": 30, "method": "_kiro/terminal/write",
                           "params": {"sessionId": "s", "terminalId": terminal, "input": "test\n"}}
                coordinator.submit(message)
                self.assertTrue(approval.wait(5))
                self.assertFalse(adapter.replies)
                self.assertEqual(coordinator.review_input(message), r"test\n")
                coordinator.decide(message, allow=True)
                self.assertTrue(adapter.event.wait(5))
                self.assertEqual(adapter.replies[0][1], {})
                params = {"sessionId": "s", "terminalId": terminal}
                self.assertEqual(bridge.wait_for_exit(params)["exitCode"], 0)
                self.assertIn("accepted", bridge.output(params)["output"])
                bridge.release(params)
                self.assertFalse(fatals)
            finally:
                coordinator.close()
                backend.close()

    def test_provider_request_runs_only_after_approval_and_returns_real_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            backend = RustCommandBackend(Path(os.environ["COFAI_RUST_BACKEND_TEST"]), root)
            backend.start()
            backend.open_session("engineer")
            bridge = AcpTerminalBridge(backend, "engineer", "s", root)
            adapter, approval = Adapter(), threading.Event()
            fatals = []
            coordinator = AcpTerminalCoordinator(bridge, adapter, lambda message, proposal: approval.set(), fatals.append)
            def response(message):
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    match = next((item for item in adapter.replies if item[0] is message), None)
                    if match:
                        return match
                    time.sleep(0.01)
                self.fail("Timed out waiting for terminal response")
            try:
                marker = root / "marker"
                create = {"id": 1, "method": "terminal/create", "params": {"sessionId": "s", "command": sys.executable,
                          "args": ["-c", "import pathlib,sys; pathlib.Path(sys.argv[1]).write_text('ran'); print('hello')", str(marker)]}}
                coordinator.submit(create)
                self.assertTrue(approval.wait(5))
                self.assertFalse(marker.exists())
                coordinator.decide(create, allow=True)
                terminal_id = response(create)[1]["terminalId"]
                wait = {"id": 2, "method": "terminal/wait_for_exit", "params": {"sessionId": "s", "terminalId": terminal_id}}
                coordinator.submit(wait)
                self.assertEqual(response(wait)[1]["exitCode"], 0)
                output = {"id": 3, "method": "terminal/output", "params": wait["params"]}
                coordinator.submit(output)
                self.assertIn("hello", response(output)[1]["output"])
                release = {"id": 4, "method": "terminal/release", "params": wait["params"]}
                coordinator.submit(release)
                self.assertEqual(response(release)[1], {})
                self.assertEqual(marker.read_text(), "ran")
                self.assertFalse(fatals)
            finally:
                coordinator.close()
                backend.close()
