"""User-submitted command flow against fixtures and the real Rust backend."""
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from companion_cli.hub.rust_command_backend import RustCommandBackend
from companion_cli.hub.transport import RemoteRpcError, TransportError
from companion_cli.hub.user_command import UserCommandRun


class FakeBackend:
    def __init__(self):
        self.calls = []
        self.running = threading.Event()
        self.proposal_entered = threading.Event()
        self.proposal_release = threading.Event()
        self.block_proposal = False
        self.outcome = {"kind": "exited", "detail": 7}
        self.fail = None
        self.stdout = b"out \xe2\x98\x83"
        self.stderr = b"err"
        self.cancelled = False

    def propose_user(self, session, proposal):
        self.calls.append(("propose", session, proposal))
        if self.block_proposal:
            self.proposal_entered.set()
            if not self.proposal_release.wait(3):
                raise RuntimeError("test timeout")
        return {"id": 1, "status": "approved"}

    def withdraw(self, session, proposal_id):
        self.calls.append(("withdraw", proposal_id))
        if self.fail == "withdraw":
            raise TransportError("reply lost")

    def start_command(self, session, proposal_id):
        self.calls.append(("start", proposal_id))
        if self.fail == "start":
            raise TransportError("reply lost")
        return {"state": "launch_requested", "proposal_id": proposal_id}

    def command_status(self, session, proposal_id):
        self.running.set()
        state = "finished" if self.cancelled else "running"
        return {"state": state, "stdout_bytes": len(self.stdout), "stderr_bytes": len(self.stderr),
                "truncated": False, **({"outcome": self.outcome} if state == "finished" else {})}

    def command_output(self, session, proposal_id, stream, offset, limit):
        # One byte at a time exercises incremental UTF-8 decoding.
        data = getattr(self, stream)[offset:offset + 1]
        return {"bytes": list(data), "next_offset": offset + len(data)}

    def cancel_command(self, session, proposal_id):
        self.calls.append(("cancel", proposal_id))
        if self.fail == "finished_before_cancel":
            self.cancelled = True
            raise TransportError("already finished")
        if self.fail == "cancel":
            raise TransportError("reply lost")
        self.cancelled = True
        return {"state": "cancellation_requested"}

    def release_command(self, session, proposal_id):
        self.calls.append(("release", proposal_id))
        if self.fail == "release":
            raise TransportError("reply lost")


class UserCommandTests(unittest.TestCase):
    def setUp(self):
        self.backend = FakeBackend()
        self.events, self.fatals = [], []
        self.done, self.failed = threading.Event(), threading.Event()
        def emit(event):
            self.events.append(event)
            if event["type"] in ("user_command_finished", "user_command_error"):
                self.done.set()
        def fatal(message):
            self.fatals.append(message)
            self.failed.set()
        self.runner = UserCommandRun(lambda: self.backend, "agent", emit, fatal)
        self.addCleanup(self.runner.close)

    def test_live_output_and_observed_cancellation_are_distinct(self):
        self.backend.outcome = {"kind": "cancelled"}
        self.runner.start(["python", "-c", "print('hello')"])
        self.assertTrue(self.backend.running.wait(3))
        self.runner.cancel()
        self.assertTrue(self.done.wait(3))
        types = [event["type"] for event in self.events]
        self.assertIn("user_command_started", types)
        self.assertIn("user_command_cancel_requested", types)
        self.assertEqual(self.events[-1]["outcome"], {"kind": "cancelled"})
        self.assertEqual("".join(event["text"] for event in self.events if event["type"] == "user_command_output" and event["stream"] == "stdout"), "out ☃")
        self.assertEqual(self.runner.snapshot()["stdout"], self.backend.stdout)
        self.assertEqual(self.runner.snapshot()["stderr"], self.backend.stderr)
        self.assertEqual(self.backend.calls[0][2]["version"], 1)
        self.assertEqual(self.backend.calls[0][2]["argv"], ["python", "-c", "print('hello')"])
        self.assertEqual([call[0] for call in self.backend.calls], ["propose", "start", "cancel", "release"])
        self.assertFalse(self.fatals)

    def test_timeout_is_validated_and_passed_to_backend(self):
        for value in (True, 999, 3_600_001, "1000"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.runner.start(["python"], timeout_ms=value)
        self.assertFalse(self.backend.calls)
        self.backend.cancelled = True
        self.runner.start(["python", "--timeout", "argument"], timeout_ms=2_000)
        self.assertTrue(self.done.wait(3))
        proposal = self.backend.calls[0][2]
        self.assertEqual(proposal["timeout_ms"], 2_000)
        self.assertEqual(proposal["argv"], ["python", "--timeout", "argument"])

    def test_explicit_proposal_rejection_does_not_stop_session(self):
        def reject(session, proposal):
            raise RemoteRpcError({"message": "invalid command arguments"})
        self.backend.propose_user = reject
        self.runner.start(["python"])
        self.assertTrue(self.done.wait(3))
        self.assertEqual(self.events[-1]["type"], "user_command_error")
        self.assertIn("invalid command arguments", self.events[-1]["message"])
        self.assertFalse(self.fatals)
        self.assertFalse(any(call[0] == "start" for call in self.backend.calls))

    def test_windows_line_endings_are_normalized_across_output_chunks(self):
        self.backend.stdout = b"first\r\nsecond\r\n"
        self.backend.outcome = {"kind": "cancelled"}
        self.runner.start(["python"])
        self.assertTrue(self.backend.running.wait(3))
        self.runner.cancel()
        self.assertTrue(self.done.wait(3))
        rendered = "".join(event["text"] for event in self.events
                           if event["type"] == "user_command_output" and event["stream"] == "stdout")
        self.assertEqual(rendered, "first\nsecond\n")
        self.assertEqual(self.runner.snapshot()["stdout"], b"first\r\nsecond\r\n")

    def test_cancel_during_proposal_withdraws_without_starting(self):
        self.backend.block_proposal = True
        self.runner.start(["python"])
        self.assertTrue(self.backend.proposal_entered.wait(3))
        self.runner.cancel()
        self.backend.proposal_release.set()
        self.assertTrue(self.done.wait(3))
        self.assertEqual([call[0] for call in self.backend.calls], ["propose", "withdraw"])
        self.assertEqual(self.events[-1]["outcome"], {"kind": "not_started"})
        self.assertFalse(self.fatals)

    def test_lost_start_response_is_never_retried_and_stops_session(self):
        self.backend.fail = "start"
        self.runner.start(["python"])
        self.assertTrue(self.failed.wait(3))
        self.assertEqual([call[0] for call in self.backend.calls], ["propose", "start"])
        self.assertEqual(self.events[-1]["type"], "user_command_error")

    def test_lost_cancel_response_is_not_retried(self):
        self.backend.fail = "cancel"
        self.runner.start(["python"])
        self.assertTrue(self.backend.running.wait(3))
        self.runner.cancel()
        self.assertTrue(self.failed.wait(3))
        self.assertEqual([call[0] for call in self.backend.calls].count("cancel"), 1)
        self.assertFalse(any(event["type"] == "user_command_finished" for event in self.events))

    def test_natural_exit_racing_cancel_reports_observed_exit(self):
        self.backend.fail = "finished_before_cancel"
        self.runner.start(["python"])
        self.assertTrue(self.backend.running.wait(3))
        self.runner.cancel()
        self.assertTrue(self.done.wait(3))
        self.assertEqual(self.events[-1]["outcome"], {"kind": "exited", "detail": 7})
        self.assertEqual([call[0] for call in self.backend.calls].count("cancel"), 1)
        self.assertFalse(any(event["type"] == "user_command_cancel_requested" for event in self.events))
        self.assertFalse(self.fatals)

    def test_release_failure_retains_actual_exit_and_fails_cleanup(self):
        self.backend.cancelled = True
        self.backend.fail = "release"
        self.runner.start(["python"])
        self.assertTrue(self.failed.wait(3))
        self.assertEqual(self.runner.snapshot()["outcome"], {"kind": "exited", "detail": 7})
        self.assertEqual([call[0] for call in self.backend.calls].count("release"), 1)
        self.assertEqual([event["type"] for event in self.events][-2:], ["user_command_finished", "user_command_error"])

    def test_malformed_exit_is_not_reported_as_completion(self):
        self.backend.cancelled = True
        self.backend.outcome = {"kind": "exited", "detail": True}
        self.runner.start(["python"])
        self.assertTrue(self.failed.wait(3))
        self.assertIsNone(self.runner.snapshot()["outcome"])
        self.assertFalse(any(event["type"] == "user_command_finished" for event in self.events))

    def test_setup_error_does_not_claim_a_command_ran(self):
        runner = UserCommandRun(lambda: (_ for _ in ()).throw(ValueError("unavailable")), "agent", self.events.append, self.fatals.append)
        runner.start(["python"])
        deadline = time.monotonic() + 3
        while runner.snapshot()["active"] and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertEqual(self.events[-1]["type"], "user_command_error")
        self.assertFalse(self.fatals)
        runner.close()


@unittest.skipUnless(os.name == "nt" and os.environ.get("COFAI_RUST_BACKEND_TEST"),
                     "Windows Rust backend executable not configured")
class RealUserCommandTests(unittest.TestCase):
    def test_real_cancellation_does_not_claim_success_or_write_marker(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            backend = RustCommandBackend(Path(os.environ["COFAI_RUST_BACKEND_TEST"]), root)
            backend.start()
            backend.open_session("agent")
            events, fatals, ready, done = [], [], threading.Event(), threading.Event()
            def emit(event):
                events.append(event)
                if event["type"] == "user_command_output" and "ready" in event["text"]:
                    ready.set()
                if event["type"] in ("user_command_finished", "user_command_error"):
                    done.set()
            runner = UserCommandRun(lambda: backend, "agent", emit, fatals.append)
            try:
                marker = root / "must-not-be-written"
                runner.start([sys.executable, "-c", "import pathlib,sys,time; print('ready',flush=True); time.sleep(30); pathlib.Path(sys.argv[1]).write_text('late')", str(marker)])
                self.assertTrue(ready.wait(15))
                runner.cancel()
                self.assertTrue(done.wait(15))
                self.assertEqual(events[-1]["outcome"]["kind"], "cancelled")
                self.assertFalse(marker.exists())
                self.assertFalse(fatals)
            finally:
                runner.close()
                backend.close()

    def test_real_nonzero_exit_and_separate_output(self):
        with tempfile.TemporaryDirectory() as directory:
            backend = RustCommandBackend(Path(os.environ["COFAI_RUST_BACKEND_TEST"]), Path(directory))
            backend.start()
            backend.open_session("agent")
            events, fatals, done = [], [], threading.Event()
            def emit(event):
                events.append(event)
                if event["type"] in ("user_command_finished", "user_command_error"):
                    done.set()
            runner = UserCommandRun(lambda: backend, "agent", emit, fatals.append)
            try:
                runner.start([sys.executable, "-c", "import sys; print('hello'); print('warning',file=sys.stderr); sys.exit(7)"])
                self.assertTrue(done.wait(15))
                self.assertEqual(events[-1]["outcome"], {"kind": "exited", "detail": 7})
                self.assertIn(b"hello", runner.snapshot()["stdout"])
                self.assertIn(b"warning", runner.snapshot()["stderr"])
                self.assertFalse(fatals)
            finally:
                runner.close()
                backend.close()
