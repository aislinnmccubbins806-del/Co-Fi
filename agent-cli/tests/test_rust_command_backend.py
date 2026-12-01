"""Opt-in real Python-to-Rust subprocess integration, with no providers."""
import os
import json
import queue
import shutil
import sys
import tempfile
import threading
import time
import unittest
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from jsonschema import Draft202012Validator

from companion_cli.hub.rust_command_backend import RustCommandBackend
from companion_cli.hub.manager import Session
from companion_cli.hub.terminal import Hub
from companion_cli.hub.transport import RemoteRpcError, TransportError


@unittest.skipUnless(os.environ.get("COFAI_RUST_BACKEND_TEST"), "Rust backend executable not configured")
class RustCommandBackendTests(unittest.TestCase):
    def test_unicode_and_long_session_names_keep_distinct_permissions(self):
        with tempfile.TemporaryDirectory() as directory:
            backend = RustCommandBackend(Path(os.environ['COFAI_RUST_BACKEND_TEST']), Path(directory))
            first = 'Möss Scout ' + 'x' * 50
            second = 'Möss Scout ' + 'x' * 49 + 'y'
            try:
                backend.start()
                backend.open_session(first)
                backend.open_session(second)
                # A user name resembling the private wire alias must not collide.
                backend.open_session('session-1')
                backend.set_permissions(first, 'automatic')
                backend.set_permissions(second, 'user-only')
                self.assertEqual(backend.permissions(first)['mode'], 'automatic')
                self.assertEqual(backend.permissions(second)['mode'], 'user-only')
                self.assertEqual(backend.permissions('session-1')['mode'], 'ask')
                with self.assertRaises(TransportError):
                    backend.open_session(first.upper())
                backend.close_session(first)
                backend.open_session(first)
                self.assertEqual(backend.permissions(first)['mode'], 'ask')
                self.assertEqual(backend.permissions(second)['mode'], 'user-only')
            finally:
                backend.close()

    @unittest.skipUnless(os.name == 'nt', 'Windows Rust environment comparison')
    def test_version_two_environment_validation_agrees_with_real_backend(self):
        from companion_cli.hub.command_request import CommandRequest
        environments = [
            [],
            [{'name': 'COFAI_TEST_VALUE', 'value': 'private-value'}, {'name': 'EMPTY', 'value': ''}],
            [{'name': 'Path', 'value': ''}, {'name': 'PATH', 'value': ''}],
            [{'name': 'BAD=NAME', 'value': 'x'}],
            [{'name': 'one', 'value': 'x' * 8192}, {'name': 'two', 'value': 'y' * 8192}],
            [{'name': 'Straße', 'value': 'one'}, {'name': 'STRASSE', 'value': 'two'}],
            [{'name': 'æ', 'value': 'one'}, {'name': 'Æ', 'value': 'two'}],
            [{'name': 'İ', 'value': 'one'}, {'name': 'i', 'value': 'two'}],
            [{'name': '😀name', 'value': 'one'}, {'name': '😀NAME', 'value': 'two'}],
        ]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            backend = RustCommandBackend(Path(os.environ['COFAI_RUST_BACKEND_TEST']), root)
            try:
                backend.start()
                backend.open_session('engineer')
                for env in environments:
                    document = {'version': 2, 'argv': [sys.executable], 'cwd': '.', 'timeout_ms': 10000,
                                'output_limit_bytes': 1024, 'env': env}
                    try:
                        helper = CommandRequest.from_document(document, root)
                        python_valid = True
                    except ValueError:
                        helper = None
                        python_valid = False
                    try:
                        proposal = backend.propose_agent('engineer', document)
                        rust_valid = True
                    except RemoteRpcError:
                        rust_valid = False
                    self.assertEqual(python_valid, rust_valid, f'Validators disagreed for {len(env)} overrides')
                    if rust_valid:
                        self.assertNotIn('private-value', repr(helper))
                        inspection = backend.inspect('engineer', proposal['id'])
                        self.assertEqual(inspection['env_names'], [item['name'] for item in env])
                        self.assertNotIn('private-value', str(inspection))
                        backend.withdraw('engineer', proposal['id'])
            finally:
                backend.close()

    def test_request_boundaries_agree_with_real_backend(self):
        from companion_cli.hub.command_request import CommandRequest

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'workspace'
            root.mkdir()
            (Path(directory) / 'outside').mkdir()
            base = {'version': 1, 'argv': [sys.executable], 'cwd': '.',
                    'timeout_ms': 1000, 'output_limit_bytes': 1024}
            cases = [
                ('baseline', {}, True),
                ('v1 environment', {'env': []}, False),
                ('v2 missing environment', {'version': 2}, False),
                ('v2 null environment', {'version': 2, 'env': None}, False),
                ('v2 empty environment', {'version': 2, 'env': []}, True),
                ('128 arguments', {'argv': [sys.executable] + [''] * 127}, True),
                ('129 arguments', {'argv': [sys.executable] + [''] * 128}, False),
                ('empty executable', {'argv': ['']}, False),
                ('argument with nul', {'argv': [sys.executable, '\0']}, False),
                ('argument maximum', {'argv': [sys.executable, 'x' * 8192]}, True),
                ('argument too long', {'argv': [sys.executable, 'x' * 8193]}, False),
                ('outside workspace', {'cwd': '../outside'}, False),
                ('missing directory', {'cwd': 'missing'}, False),
                ('minimum timeout', {'timeout_ms': 1000}, True),
                ('maximum timeout', {'timeout_ms': 3600000}, True),
                ('timeout below minimum', {'timeout_ms': 999}, False),
                ('timeout above maximum', {'timeout_ms': 3600001}, False),
                ('boolean timeout', {'timeout_ms': True}, False),
                ('minimum output', {'output_limit_bytes': 1024}, True),
                ('maximum output', {'output_limit_bytes': 1048576}, True),
                ('output below minimum', {'output_limit_bytes': 1023}, False),
                ('output above maximum', {'output_limit_bytes': 1048577}, False),
                ('unknown field', {'extra': 1}, False),
                ('128 environment entries', {'version': 2, 'env': [{'name': f'V{i}', 'value': ''} for i in range(128)]}, True),
                ('129 environment entries', {'version': 2, 'env': [{'name': f'V{i}', 'value': ''} for i in range(129)]}, False),
                ('environment name maximum', {'version': 2, 'env': [{'name': 'N' * 256, 'value': ''}]}, True),
                ('environment name too long', {'version': 2, 'env': [{'name': 'N' * 257, 'value': ''}]}, False),
                ('environment value maximum', {'version': 2, 'env': [{'name': 'N', 'value': 'x' * 8192}]}, True),
                ('environment value too long', {'version': 2, 'env': [{'name': 'N', 'value': 'x' * 8193}]}, False),
                ('environment name separator', {'version': 2, 'env': [{'name': 'A=B', 'value': ''}]}, False),
                ('environment name control', {'version': 2, 'env': [{'name': 'A\nB', 'value': ''}]}, False),
                ('environment value nul', {'version': 2, 'env': [{'name': 'A', 'value': '\0'}]}, False),
                ('environment block maximum', {'version': 2, 'env': [{'name': 'A', 'value': 'x' * 8192}, {'name': 'B', 'value': 'x' * 8185}]}, True),
                ('environment block too large', {'version': 2, 'env': [{'name': 'A', 'value': 'x' * 8192}, {'name': 'B', 'value': 'x' * 8186}]}, False),
            ]
            backend = RustCommandBackend(Path(os.environ['COFAI_RUST_BACKEND_TEST']), root)
            try:
                backend.start()
                backend.open_session('engineer')
                for label, changes, expected in cases:
                    with self.subTest(case=label):
                        document = {**base, **changes}
                        try:
                            CommandRequest.from_document(document, root)
                            python_valid = True
                        except ValueError:
                            python_valid = False
                        try:
                            proposal = backend.propose_agent('engineer', document)
                            rust_valid = True
                        except RemoteRpcError:
                            rust_valid = False
                        if rust_valid:
                            backend.withdraw('engineer', proposal['id'])
                        self.assertEqual(python_valid, expected, 'Python validation')
                        self.assertEqual(rust_valid, expected, 'Rust validation')
            finally:
                backend.close()

    def test_status_version_negotiation_accepts_legacy_but_rejects_mismatch(self):
        with tempfile.TemporaryDirectory() as directory:
            backend = RustCommandBackend(Path(os.environ['COFAI_RUST_BACKEND_TEST']), Path(directory))
            legacy = {'state': 'running', 'stdout_bytes': 0, 'stderr_bytes': 0, 'truncated': False}
            with patch.object(backend, '_call', return_value=legacy):
                backend.capabilities = {'version': 1}
                self.assertEqual(backend.command_status('a', 1), legacy)
                backend.capabilities = {'command_status_versions': [1]}
                with self.assertRaisesRegex(TransportError, 'version'):
                    backend.command_status('a', 1)
            for version in (2, True, '1', None):
                with self.subTest(version=version), patch.object(backend, '_call', return_value={**legacy, 'version': version}):
                    with self.assertRaisesRegex(TransportError, 'version'):
                        backend.command_status('a', 1)

    def test_invalid_advertised_status_versions_fail_startup(self):
        base = {'version': 1, 'command_execution': True, 'approval_modes': ['ask', 'automatic', 'user-only']}
        with tempfile.TemporaryDirectory() as directory:
            for versions in ([True], [], '1'):
                with self.subTest(versions=versions):
                    backend = RustCommandBackend(Path(os.environ['COFAI_RUST_BACKEND_TEST']), Path(directory))
                    with patch.object(backend.transport, 'start'), patch.object(backend.transport, 'close') as close, \
                         patch.object(backend, '_call', return_value={**base, 'command_status_versions': versions}):
                        with self.assertRaisesRegex(TransportError, 'status capabilities'):
                            backend.start()
                        close.assert_called_once()

    def test_input_proposal_negotiation_keeps_legacy_and_rejects_unknown_versions(self):
        with tempfile.TemporaryDirectory() as directory:
            backend = RustCommandBackend(Path(os.environ['COFAI_RUST_BACKEND_TEST']), Path(directory))
            with patch.object(backend, '_call', return_value={'input_id': 7, 'state': 'pending'}) as call:
                backend.capabilities = {'version': 1}
                backend.propose_input('agent', 3, 'hello')
                call.assert_called_once_with('experimental.input.propose',
                                             {'session': 'agent', 'proposal_id': 3, 'input': 'hello'})
                call.reset_mock()
                backend.capabilities = {'input_proposal_versions': [1]}
                call.return_value = {'version': 1, 'input_id': 7, 'state': 'pending'}
                backend.propose_input('agent', 3, 'hello')
                call.assert_called_once_with('experimental.input.propose',
                                             {'version': 1, 'session': 'agent', 'proposal_id': 3, 'input': 'hello'})
                for versions in ([], [2], [True], '1'):
                    with self.subTest(versions=versions):
                        call.reset_mock()
                        backend.capabilities = {'input_proposal_versions': versions}
                        with self.assertRaisesRegex(TransportError, 'input proposal version'):
                            backend.propose_input('agent', 3, 'hello')
                        call.assert_not_called()
                backend.capabilities = {'input_proposal_versions': [1]}
                for result in ({'input_id': 7, 'state': 'pending'},
                               {'version': True, 'input_id': 7, 'state': 'pending'},
                               {'version': 1, 'input_id': 0, 'state': 'pending'},
                               {'version': 1, 'input_id': 7, 'state': 'sent'},
                               {'version': 1, 'input_id': 7, 'state': 'pending', 'extra': True}):
                    with self.subTest(result=result):
                        call.reset_mock()
                        call.return_value = result
                        with self.assertRaisesRegex(TransportError, 'outcome may be unknown'):
                            backend.propose_input('agent', 3, 'hello')
                        self.assertEqual(call.call_count, 1)

    def test_invalid_input_proposal_capabilities_fail_startup(self):
        base = {'version': 1, 'command_execution': True, 'approval_modes': ['ask', 'automatic', 'user-only']}
        with tempfile.TemporaryDirectory() as directory:
            for versions in ([True], '1', None):
                with self.subTest(versions=versions):
                    backend = RustCommandBackend(Path(os.environ['COFAI_RUST_BACKEND_TEST']), Path(directory))
                    with patch.object(backend.transport, 'start'), patch.object(backend.transport, 'close') as close, \
                         patch.object(backend, '_call', return_value={**base, 'input_proposal_versions': versions}):
                        with self.assertRaisesRegex(TransportError, 'input proposal capabilities'):
                            backend.start()
                        close.assert_called_once()

    @unittest.skipUnless(os.name == 'nt', 'Windows backend cleanup check')
    def test_close_during_real_backend_start_reaps_process_before_return(self):
        entered, release, cleaned, finished = (threading.Event() for _ in range(4))
        instances = []
        class PausedBackend(RustCommandBackend):
            def __init__(self, executable, workspace):
                super().__init__(executable, workspace)
                self.open_calls = 0
                instances.append(self)
            def start(self):
                capabilities = super().start()
                entered.set()
                if not release.wait(8):
                    raise RuntimeError('test timeout')
                return capabilities
            def open_session(self, name):
                self.open_calls += 1
                return super().open_session(name)
            def close(self):
                try:
                    super().close()
                finally:
                    cleaned.set()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hub = Hub(root, command_backend_executable=Path(os.environ['COFAI_RUST_BACKEND_TEST']))
            session = Session('engineer', SimpleNamespace(close=lambda: None), 'kiro', status='ready')
            hub.manager.sessions['engineer'] = session
            hub.lines['engineer'] = deque()
            try:
                with patch('companion_cli.hub.terminal.RustCommandBackend', PausedBackend):
                    self.assertTrue(hub.submit('/agent permissions'))
                    self.assertTrue(entered.wait(5))
                    process = instances[0].transport.process
                    self.assertIsNotNone(process)
                    self.assertIsNone(process.poll())
                    closer = threading.Thread(target=lambda: (hub.close(), finished.set()))
                    closer.start()
                    self.assertFalse(finished.wait(.2))
                    release.set()
                    closer.join(6)
                    self.assertTrue(finished.is_set())
                    self.assertTrue(cleaned.is_set())
                    self.assertIsNotNone(process.poll(), 'backend process was still running after close')
                    self.assertEqual(instances[0].open_calls, 0)
                    root.rmdir()
            finally:
                release.set()
                hub.close()

    @unittest.skipUnless(os.name == "nt", "The real command runner currently supports Windows")
    def test_experimental_pipe_input_through_real_backend_client(self):
        with tempfile.TemporaryDirectory() as directory:
            backend = RustCommandBackend(Path(os.environ["COFAI_RUST_BACKEND_TEST"]), Path(directory))
            try:
                backend.start()
                backend.open_session("engineer")
                backend.open_session("reviewer")
                document = {"version": 1, "argv": [sys.executable, "-u", "-c",
                            "import sys; s=sys.stdin.readline(); print('accepted' if s=='secret-value\\n' else 'bad',flush=True)"],
                            "cwd": ".", "timeout_ms": 10000, "output_limit_bytes": 4096}
                proposal = backend.propose_agent_with_input("engineer", document)
                run = proposal["id"]
                self.assertTrue(backend.inspect("engineer", run)["input_pipe"])
                backend.decide("engineer", run, True)
                self.assertEqual(backend.start_command_with_input("engineer", run)["state"], "launch_requested")
                deadline = time.monotonic() + 8
                while backend.command_status("engineer", run)["state"] != "running":
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(0.02)
                result_schema = json.loads((Path(__file__).resolve().parents[2] / 'shared' / 'schemas' /
                                            'terminal-input-proposal-result.schema.json').read_text(encoding='utf-8'))
                validator = Draft202012Validator(result_schema)
                backend.set_permissions("engineer", "user-only")
                denied = backend.propose_input("engineer", run, "denied-preview")
                validator.validate(denied)
                self.assertEqual(denied["state"], "denied")
                backend.acknowledge_input("engineer", run, denied["input_id"])
                backend.set_permissions("engineer", "automatic")
                automatic = backend.propose_input("engineer", run, "automatic-preview")
                validator.validate(automatic)
                self.assertEqual(automatic["state"], "approved")
                backend.withdraw_input("engineer", run, automatic["input_id"])
                backend.acknowledge_input("engineer", run, automatic["input_id"])
                backend.set_permissions("engineer", "ask")
                request = backend.propose_input("engineer", run, "secret-value\n")
                validator.validate(request)
                self.assertEqual(request["state"], "pending")
                input_id = request["input_id"]
                with self.assertRaises(TransportError):
                    backend.review_input("reviewer", run, input_id)
                self.assertEqual(backend.review_input("engineer", run, input_id)["escaped"], r"secret-value\n")
                backend.decide_input("engineer", run, input_id, True)
                self.assertEqual(backend.send_input("engineer", run, input_id)["state"], "queued")
                while backend.input_status("engineer", run, input_id)["state"] != "pipe_written":
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(0.02)
                while backend.command_status("engineer", run)["state"] != "finished":
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(0.02)
                output = backend.command_output("engineer", run, "stdout", 0)
                self.assertIn(b"accepted", bytes(output["bytes"]))
                audit = str(backend.audit("engineer"))
                for content in ("secret-value", "denied-preview", "automatic-preview"):
                    self.assertNotIn(content, audit)
                backend.acknowledge_input("engineer", run, input_id)
                backend.release_command("engineer", run)
            finally:
                backend.close()

    @unittest.skipUnless(os.name == "nt", "The real command runner currently supports Windows")
    def test_disconnect_closes_running_backend_without_screen_poll(self):
        class Adapter:
            def __init__(self):
                self.events = queue.Queue()
            def start(self):
                return "session"
            def next_event(self, timeout):
                return self.events.get(timeout=timeout)
            def close(self):
                pass

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hub = Hub(root, command_backend_executable=Path(os.environ["COFAI_RUST_BACKEND_TEST"]))
            adapter = Adapter()
            session = hub.manager.add("engineer", lambda: adapter, provider="kiro")
            hub.lines["engineer"] = deque()
            try:
                deadline = time.monotonic() + 15
                while session.status != "ready" and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertEqual(session.status, "ready")
                backend = hub._get_command_backend("engineer", session)
                marker = root / "late.txt"
                program = "import pathlib,sys,time; print('started',flush=True); time.sleep(1.5); pathlib.Path(sys.argv[1]).write_text('bad')"
                document = {"version": 1, "argv": [sys.executable, "-c", program, str(marker)], "cwd": ".",
                            "timeout_ms": 10000, "output_limit_bytes": 1024}
                proposed = backend.propose_user("engineer", document)
                backend.start_command("engineer", proposed["id"])
                while time.monotonic() < deadline:
                    status = backend.command_status("engineer", proposed["id"])
                    if status["stdout_bytes"]:
                        break
                    time.sleep(0.02)
                self.assertGreater(status["stdout_bytes"], 0)
                adapter.events.put({"method": "cofai/transport_closed", "params": {"reason": "test"}})
                while backend.transport.process.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertIsNotNone(backend.transport.process.poll())
                time.sleep(1.7)
                self.assertFalse(marker.exists())
            finally:
                hub.close()

    def test_hub_permission_controls_use_independent_rust_sessions(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), command_backend_executable=Path(os.environ["COFAI_RUST_BACKEND_TEST"]))
            for name in ("engineer", "reviewer"):
                session = Session(name, SimpleNamespace(close=lambda: None), "kiro")
                session.status = "ready"
                hub.manager.sessions[name] = session
                hub.lines[name] = deque()

            def wait(name):
                deadline = time.monotonic() + 15
                while name in hub._command_pending and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(0.01)
                hub.poll()
                self.assertNotIn(name, hub._command_pending)

            try:
                self.assertTrue(hub.submit("/agent permissions automatic"))
                wait("engineer")
                self.assertTrue(any("permission] automatic" in line for line in hub.lines["engineer"]))
                self.assertTrue(any("callbacks are not connected" in line for line in hub.lines["engineer"]))
                hub.selected = 1
                self.assertTrue(hub.submit("/agent permissions"))
                wait("reviewer")
                self.assertTrue(any("permission] ask" in line for line in hub.lines["reviewer"]))
                self.assertTrue(hub.submit("/agent audit"))
                wait("reviewer")
                self.assertTrue(any("no command activity" in line for line in hub.lines["reviewer"]))
                self.assertTrue(hub.submit("/agent close"))
                self.assertNotIn("reviewer", hub.manager.sessions)
                self.assertEqual(hub.active(), "engineer")
            finally:
                hub.close()

    def test_real_backend_preserves_session_boundaries_and_denies_execution(self):
        with tempfile.TemporaryDirectory() as directory:
            backend = RustCommandBackend(Path(os.environ["COFAI_RUST_BACKEND_TEST"]), Path(directory))
            try:
                self.assertEqual(backend.start()["command_execution"], os.name == "nt")
                self.assertEqual(backend.open_session("engineer")["mode"], "ask")
                backend.open_session("reviewer")
                backend.set_permissions("reviewer", "automatic")
                proposal = {"version": 1, "argv": ["python", "private instruction"], "cwd": ".",
                            "timeout_ms": 10000, "output_limit_bytes": 4096}
                submitted = backend.propose_agent("engineer", proposal)
                self.assertEqual(submitted["status"], "pending")
                with self.assertRaises(TransportError):
                    backend.inspect("reviewer", submitted["id"])
                with self.assertRaises(TransportError):
                    backend.decide("reviewer", submitted["id"], True)
                backend.decide("engineer", submitted["id"], True)
                self.assertEqual(backend.inspect("engineer", submitted["id"])["status"], "approved")
                self.assertNotIn("private instruction", str(backend.audit("engineer")))
                with self.assertRaises(TransportError):
                    backend.transport.request("command.execute", {"session": "engineer", "proposal_id": submitted["id"]})
                backend.close_session("engineer")
                backend.open_session("engineer")
                with self.assertRaises(TransportError):
                    backend.inspect("engineer", submitted["id"])
            finally:
                backend.close()

    @unittest.skipUnless(os.name == "nt", "The real command runner currently supports Windows")
    def test_approved_command_runs_and_cancelled_command_does_not_finish_as_success(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            backend = RustCommandBackend(Path(os.environ["COFAI_RUST_BACKEND_TEST"]), root)
            try:
                capabilities = backend.start()
                self.assertTrue(capabilities["command_execution"])
                self.assertEqual(capabilities['command_status_versions'], [1])
                schema = json.loads((Path(__file__).resolve().parents[2] / 'shared' / 'schemas' / 'command-status.schema.json').read_text(encoding='utf-8'))
                validator = Draft202012Validator(schema)
                backend.open_session("engineer")
                backend.open_session("reviewer")
                marker = root / "approved.txt"
                program = "import pathlib,sys; pathlib.Path(sys.argv[1]).write_text('ran'); print('hello'); print('warning',file=sys.stderr)"
                document = {"version": 1, "argv": [sys.executable, "-c", program, str(marker)], "cwd": ".",
                            "timeout_ms": 10000, "output_limit_bytes": 4096}
                proposal = backend.propose_agent("engineer", document)
                with self.assertRaises(TransportError):
                    backend.start_command("engineer", proposal["id"])
                self.assertFalse(marker.exists())
                backend.decide("engineer", proposal["id"], True)
                self.assertEqual(backend.start_command("engineer", proposal["id"])["state"], "launch_requested")
                with self.assertRaises(TransportError):
                    backend.command_status("reviewer", proposal["id"])
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    status = backend.command_status("engineer", proposal["id"])
                    validator.validate(status)
                    if status["state"] == "finished":
                        break
                    time.sleep(0.02)
                self.assertEqual(status["state"], "finished")
                self.assertEqual(status["outcome"], {"kind": "exited", "detail": 0})
                self.assertTrue(status["audit_recorded"])
                self.assertEqual(marker.read_text(), "ran")
                output = backend.command_output("engineer", proposal["id"], "stdout", 0)
                self.assertEqual(bytes(output["bytes"]).strip(), b"hello")
                error = backend.command_output("engineer", proposal["id"], "stderr", 0)
                self.assertEqual(bytes(error["bytes"]).strip(), b"warning")
                combined = bytes(backend.command_output("engineer", proposal["id"], "combined", 0)["bytes"])
                self.assertIn(b"hello", combined)
                self.assertIn(b"warning", combined)
                actions = [event["action"] for event in backend.audit("engineer")["events"]]
                self.assertLess(actions.index("started"), actions.index("exited"))
                backend.release_command("engineer", proposal["id"])

                marker2 = root / "cancelled.txt"
                slow = "import pathlib,sys,time; print('started',flush=True); time.sleep(3); pathlib.Path(sys.argv[1]).write_text('bad')"
                document["argv"] = [sys.executable, "-c", slow, str(marker2)]
                proposal = backend.propose_agent("engineer", document)
                backend.decide("engineer", proposal["id"], True)
                backend.start_command("engineer", proposal["id"])
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    status = backend.command_status("engineer", proposal["id"])
                    validator.validate(status)
                    if status["stdout_bytes"]:
                        break
                    time.sleep(0.02)
                self.assertGreater(status["stdout_bytes"], 0)
                self.assertEqual(backend.cancel_command("engineer", proposal["id"])["state"], "cancellation_requested")
                while time.monotonic() < deadline:
                    status = backend.command_status("engineer", proposal["id"])
                    validator.validate(status)
                    if status["state"] == "finished":
                        break
                    time.sleep(0.02)
                self.assertEqual(status["outcome"]["kind"], "cancelled")
                self.assertFalse(marker2.exists())
                removable = root / 'will-disappear.exe'
                shutil.copy2(os.environ['COFAI_RUST_BACKEND_TEST'], removable)
                missing = backend.propose_user('engineer', {'version': 1, 'argv': [str(removable)], 'cwd': '.',
                    'timeout_ms': 10000, 'output_limit_bytes': 1024})
                removable.unlink()
                backend.start_command('engineer', missing['id'])
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    status = backend.command_status('engineer', missing['id'])
                    validator.validate(status)
                    if status['state'] == 'finished':
                        break
                    time.sleep(.02)
                self.assertEqual(status['outcome']['kind'], 'start_failed')
                for bad in ({'version': 1, 'state': 'finished', 'stdout_bytes': 0, 'stderr_bytes': 0, 'truncated': False},
                            {'version': 1, 'state': 'running', 'stdout_bytes': 0, 'stderr_bytes': 0, 'truncated': False, 'outcome': {'kind': 'exited', 'detail': 0}},
                            {'version': 1, 'state': 'finished', 'stdout_bytes': 0, 'stderr_bytes': 0, 'truncated': False, 'audit_recorded': True, 'outcome': {'kind': 'exited'}}):
                    self.assertFalse(validator.is_valid(bad))
            finally:
                backend.close()

    @unittest.skipUnless(os.name == "nt", "The real command runner currently supports Windows")
    def test_modes_apply_per_session_and_policy_changes_revoke_unstarted_approval(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            backend = RustCommandBackend(Path(os.environ["COFAI_RUST_BACKEND_TEST"]), root)
            try:
                backend.start()
                backend.open_session("engineer")
                backend.open_session("reviewer")
                document = {"version": 1, "argv": [sys.executable, "-c", "print('done')"], "cwd": ".",
                            "timeout_ms": 10000, "output_limit_bytes": 1024}
                pending = backend.propose_agent("engineer", document)
                backend.decide("engineer", pending["id"], True)
                backend.set_permissions("engineer", "user-only")
                with self.assertRaises(TransportError):
                    backend.start_command("engineer", pending["id"])
                rejected = backend.propose_agent("engineer", document)
                self.assertEqual(rejected["status"], "denied")
                direct = backend.propose_user("engineer", document)
                self.assertEqual(direct["status"], "approved")
                backend.set_permissions("reviewer", "automatic")
                auto = backend.propose_agent("reviewer", document)
                self.assertEqual(auto["status"], "approved")
                backend.start_command("reviewer", auto["id"])
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    status = backend.command_status("reviewer", auto["id"])
                    if status["state"] == "finished":
                        break
                    time.sleep(0.02)
                self.assertEqual(status["outcome"], {"kind": "exited", "detail": 0})
                self.assertIn("approved_by_policy", [event["action"] for event in backend.audit("reviewer")["events"]])
                with self.assertRaises(TransportError):
                    backend.command_output("engineer", auto["id"], "stdout", 0)
                self.assertEqual(backend.permissions("engineer")["mode"], "user-only")
            finally:
                backend.close()
