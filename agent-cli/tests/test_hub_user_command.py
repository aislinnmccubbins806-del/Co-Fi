"""Exercise direct user commands through the hub and real Rust backend."""
import os
import sys
import tempfile
import time
import unittest
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from companion_cli.hub.manager import Session
from companion_cli.hub.rust_command_backend import RustCommandBackend
from companion_cli.hub.terminal import Hub
from companion_cli.hub.transport import TransportError


@unittest.skipUnless(os.name == "nt" and os.environ.get("COFAI_RUST_BACKEND_TEST"),
                     "Windows Rust backend executable not configured")
class HubUserCommandTests(unittest.TestCase):
    def test_definite_permission_change_rejection_keeps_session_available(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), command_backend_executable=Path(os.environ['COFAI_RUST_BACKEND_TEST']))
            session = Session('one', SimpleNamespace(close=lambda: None), 'kiro', status='ready')
            hub.manager.sessions['one'] = session
            hub.lines['one'] = deque()
            try:
                backend = hub._get_command_backend('one', session)
                proposal = backend.propose_agent('one', {'version': 1, 'argv': [sys.executable], 'cwd': '.',
                                                         'timeout_ms': 10000, 'output_limit_bytes': 1024})
                self.assertEqual(proposal['status'], 'pending')
                self.assertTrue(hub.submit('/agent permissions automatic'), hub.notice)
                deadline = time.monotonic() + 15
                while 'one' in hub._command_pending and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(0.02)
                hub.poll()
                self.assertNotIn('one', hub._command_pending)
                self.assertEqual(session.status, 'ready')
                self.assertEqual(backend.permissions('one')['mode'], 'ask')
                self.assertIn('Command settings error', str(hub.lines['one']))
                backend.withdraw('one', proposal['id'])
            finally:
                hub.close()

    def test_lost_permission_change_reply_stops_only_affected_session(self):
        self._check_uncertain_permission_change(lost=True)

    def test_conflicting_permission_change_reply_stops_only_affected_session(self):
        self._check_uncertain_permission_change(lost=False)

    def _check_uncertain_permission_change(self, *, lost):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), command_backend_executable=Path(os.environ['COFAI_RUST_BACKEND_TEST']))
            for name in ('one', 'two'):
                hub.manager.sessions[name] = Session(name, SimpleNamespace(close=lambda: None), 'kiro', status='ready')
                hub.lines[name] = deque()
            original = RustCommandBackend.set_permissions_when_idle
            changed = []

            def lose_reply(backend, name, mode):
                result = original(backend, name, mode)
                changed.append((backend, result))
                if lost:
                    raise TransportError('simulated lost reply')
                return {'mode': 'ask'}  # A valid mode that contradicts the committed change.

            try:
                with patch.object(RustCommandBackend, 'set_permissions_when_idle', lose_reply):
                    self.assertTrue(hub.submit('/agent permissions automatic'), hub.notice)
                    deadline = time.monotonic() + 15
                    while time.monotonic() < deadline:
                        hub.poll()
                        if changed and changed[0][0].transport.process.poll() is not None:
                            break
                        time.sleep(0.02)
                self.assertEqual(len(changed), 1, 'An uncertain mutation must not be retried')
                self.assertEqual(changed[0][1]['mode'], 'automatic')
                self.assertIsNotNone(changed[0][0].transport.process.poll())
                self.assertEqual(hub.manager.sessions['one'].status, 'error')
                self.assertEqual(hub.manager.sessions['two'].status, 'ready')
                hub.poll()
                self.assertIn('permission change outcome is unknown', str(hub.lines['one']))
                self.assertFalse(hub.submit('/agent permissions'), hub.notice)
                hub.selected = 1
                self.assertTrue(hub.submit('/agent permissions'), hub.notice)
                deadline = time.monotonic() + 15
                while 'two' in hub._command_pending and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(0.02)
                hub.poll()
                self.assertIn('permission] ask', str(hub.lines['two']))
            finally:
                hub.close()

    def test_long_unicode_session_run_and_audit_keep_permissions_isolated(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), command_backend_executable=Path(os.environ['COFAI_RUST_BACKEND_TEST']))
            names = ('M\u00f6ss Scout ' + 'x' * 50, 'M\u00f6ss Scout ' + 'x' * 49 + 'y')
            for name in names:
                hub.manager.sessions[name] = Session(name, SimpleNamespace(close=lambda: None), 'kiro', status='ready')
                hub.lines[name] = deque()

            def wait_for(predicate):
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    hub.poll()
                    if predicate():
                        return
                    time.sleep(0.02)
                self.fail(f'Timed out; notice={hub.notice}')

            try:
                self.assertTrue(hub.submit('/agent permissions user-only'), hub.notice)
                wait_for(lambda: names[0] not in hub._command_pending)
                self.assertTrue(hub.submit(f'/run "{sys.executable}" -c "print(123456)"'), hub.notice)
                wait_for(lambda: names[0] not in hub._user_runs)
                self.assertIn('123456', str(hub.lines[names[0]]))
                self.assertEqual(hub.notice, 'User command exited with code 0.')
                self.assertTrue(hub.submit('/agent audit'), hub.notice)
                wait_for(lambda: names[0] not in hub._command_pending)
                self.assertIn('User-submitted command authorized', str(hub.lines[names[0]]))
                hub.selected = 1
                self.assertTrue(hub.submit('/agent permissions'), hub.notice)
                wait_for(lambda: names[1] not in hub._command_pending)
                self.assertIn('permission] ask', str(hub.lines[names[1]]))
                self.assertNotIn('123456', str(hub.lines[names[1]]))
            finally:
                hub.close()

    def test_user_only_run_streams_output_and_cancel_stops_child(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hub = Hub(root, command_backend_executable=Path(os.environ["COFAI_RUST_BACKEND_TEST"]))
            session = Session("engineer", SimpleNamespace(close=lambda: None), "kiro", status="ready")
            hub.manager.sessions["engineer"] = session
            hub.lines["engineer"] = deque()
            def wait_for(predicate):
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    hub.poll()
                    if predicate():
                        return
                    time.sleep(0.02)
                self.fail(f"Timed out; notice={hub.notice}, lines={list(hub.lines['engineer'])}")
            try:
                self.assertTrue(hub.submit("/agent permissions user-only"), hub.notice)
                wait_for(lambda: "engineer" not in hub._command_pending)
                for invalid in ("/run --timeout 0 -- python", "/run --timeout 3601 -- python",
                                "/run --timeout 2 python", "/run --timeout x -- python"):
                    self.assertFalse(hub.submit(invalid))
                    self.assertNotIn("engineer", hub._user_runs)
                timed_marker = root / "timed-marker"
                timed = "import pathlib,sys,time; time.sleep(10); pathlib.Path(sys.argv[1]).write_text('late')"
                self.assertTrue(hub.submit(f'/run --timeout 1 -- "{sys.executable}" -c "{timed}" "{timed_marker}"'), hub.notice)
                wait_for(lambda: "engineer" not in hub._user_runs)
                self.assertIn('"kind": "timed_out"', str(hub.lines["engineer"]))
                self.assertEqual(hub.notice, "User command outcome: timed_out.")
                self.assertFalse(timed_marker.exists())
                marker = root / "marker"
                program = "import pathlib,sys; pathlib.Path(sys.argv[1]).write_text('ran'); print('hello'); print('warn',file=sys.stderr)"
                self.assertTrue(hub.submit(f'/run "{sys.executable}" -c "{program}" "{marker}"'), hub.notice)
                wait_for(lambda: "engineer" not in hub._user_runs)
                lines = str(hub.lines["engineer"])
                self.assertIn("direct arguments, no shell added", lines)
                self.assertIn("hello", lines)
                self.assertNotIn("hello?", lines)
                self.assertIn("warn", lines)
                self.assertIn('"kind": "exited"', lines)
                self.assertEqual(hub.notice, "User command exited with code 0.")
                self.assertEqual(marker.read_text(), "ran")
                backend = hub._get_command_backend("engineer", session)
                self.assertIn("approved_by_user_submission", [event["action"] for event in backend.audit("engineer")["events"]])
                self.assertTrue(hub.submit("/agent audit"), hub.notice)
                wait_for(lambda: "engineer" not in hub._command_pending)
                audit = "\n".join(hub.lines["engineer"])
                self.assertIn("command audit for engineer", audit)
                self.assertIn("User-submitted command authorized | origin: user", audit)
                self.assertIn("Command exited | origin: user", audit)
                self.assertIn("exit code: 0", audit)
                self.assertNotIn(program, audit)
                batch_marker = root / "batch-marker"
                batch = root / "script.cmd"
                batch.write_text(f'@echo off\r\necho ran>"{batch_marker}"\r\n', encoding="utf-8")
                self.assertTrue(hub.submit(f'/run "{batch}"'), hub.notice)
                wait_for(lambda: "engineer" not in hub._user_runs)
                self.assertEqual(hub.notice, "User command rejected before starting; see the session above.")
                self.assertEqual(session.status, "ready")
                self.assertFalse(batch_marker.exists())
                hub.lines["engineer"].clear()
                late = root / "late"
                slow = "import pathlib,sys,time; print('ready',flush=True); time.sleep(3); pathlib.Path(sys.argv[1]).write_text('bad')"
                self.assertTrue(hub.submit(f'/run "{sys.executable}" -c "{slow}" "{late}"'), hub.notice)
                wait_for(lambda: "ready" in str(hub.lines["engineer"]))
                self.assertTrue(hub.submit("/run-cancel"), hub.notice)
                wait_for(lambda: "engineer" not in hub._user_runs)
                self.assertIn('"kind": "cancelled"', str(hub.lines["engineer"]))
                self.assertEqual(hub.notice, "User command outcome: cancelled.")
                self.assertFalse(late.exists())
            finally:
                hub.close()
