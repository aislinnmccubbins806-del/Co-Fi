"""Exercise ACP terminal translation against the actual private Rust process."""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock

from companion_cli.hub.acp_terminal import AcpTerminalBridge
from companion_cli.hub.rust_command_backend import RustCommandBackend
from companion_cli.hub.transport import TransportError


class AcpTerminalReleaseTests(unittest.TestCase):
    def test_noninteractive_preview_rejects_unexpected_input_pipe(self):
        with tempfile.TemporaryDirectory() as directory:
            backend = Mock()
            backend.propose_agent.return_value = {"id": 1, "status": "pending"}
            backend.inspect.return_value = {"argv": ["example"], "cwd": ".", "input_pipe": True}
            bridge = AcpTerminalBridge(backend, "agent", "session", Path(directory))
            with self.assertRaisesRegex(RuntimeError, "Invalid backend command preview"):
                bridge.propose({"sessionId": "session", "command": "example"})
            backend.start_command.assert_not_called()
            bridge.close()

    def test_pipe_preview_requires_backend_confirmation(self):
        with tempfile.TemporaryDirectory() as directory:
            backend = Mock()
            backend.propose_agent_with_input.return_value = {"id": 1, "status": "pending"}
            backend.inspect.return_value = {"argv": ["example"], "cwd": ".", "input_pipe": False}
            bridge = AcpTerminalBridge(backend, "agent", "session", Path(directory), input_pipe=True)
            with self.assertRaisesRegex(RuntimeError, "Invalid backend command preview"):
                bridge.propose({"sessionId": "session", "command": "example"})
            backend.start_command_with_input.assert_not_called()
            bridge.close()

    def test_input_mutation_with_lost_reply_cannot_be_replayed(self):
        with tempfile.TemporaryDirectory() as directory:
            for mutation in ("decision", "send", "withdraw", "ack"):
                with self.subTest(mutation=mutation):
                    backend = Mock()
                    backend.propose_agent_with_input.return_value = {"id": 1, "status": "pending"}
                    backend.inspect.return_value = {"argv": ["example"], "cwd": ".", "input_pipe": True}
                    backend.start_command_with_input.return_value = {"state": "launch_requested", "proposal_id": 1}
                    backend.command_status.return_value = {"state": "running"}
                    backend.propose_input.return_value = {"input_id": 5, "state": "pending"}
                    backend.decide_input.return_value = {"state": "approved"}
                    backend.send_input.return_value = {"state": "queued"}
                    backend.input_status.return_value = {"state": "pipe_written"}
                    bridge = AcpTerminalBridge(backend, "agent", "session", Path(directory), input_pipe=True)
                    command = bridge.propose({"sessionId": "session", "command": "example"})
                    bridge.decide(command.proposal_id, allow=True)
                    params = {"sessionId": "session", "terminalId": bridge.start(command.proposal_id)}
                    item = bridge.propose_input({**params, "input": "secret"})
                    self.assertNotIn("secret", repr(item))
                    if mutation in ("send", "ack"):
                        bridge.decide_input(params, item.input_id, allow=True)
                    if mutation == "ack":
                        bridge.send_input(params, item.input_id)
                        bridge.input_status(params, item.input_id)
                    operation, method = {
                        "decision": (lambda: bridge.decide_input(params, item.input_id, allow=True), backend.decide_input),
                        "send": (lambda: bridge.send_input(params, item.input_id), backend.send_input),
                        "withdraw": (lambda: bridge.withdraw_input(params, item.input_id), backend.withdraw_input),
                        "ack": (lambda: bridge.acknowledge_input(params, item.input_id), backend.acknowledge_input),
                    }[mutation]
                    method.side_effect = TransportError("reply lost")
                    before = method.call_count
                    with self.assertRaises(TransportError):
                        operation()
                    with self.assertRaises(ValueError):
                        operation()
                    with self.assertRaisesRegex(RuntimeError, "uncertain"):
                        bridge.input_status(params, item.input_id)
                    self.assertEqual(method.call_count, before + 1)
                    bridge.close()

    def test_input_review_rejects_terminal_controls_and_wrong_terminal(self):
        with tempfile.TemporaryDirectory() as directory:
            backend = Mock()
            backend.propose_agent_with_input.return_value = {"id": 1, "status": "pending"}
            backend.inspect.return_value = {"argv": ["example"], "cwd": ".", "input_pipe": True}
            backend.start_command_with_input.return_value = {"state": "launch_requested", "proposal_id": 1}
            backend.command_status.return_value = {"state": "running"}
            backend.propose_input.return_value = {"input_id": 5, "state": "pending"}
            backend.review_input.return_value = {"input_id": 5, "escaped": "\x1b[2J", "bytes": 4}
            bridge = AcpTerminalBridge(backend, "agent", "session", Path(directory), input_pipe=True)
            command = bridge.propose({"sessionId": "session", "command": "example"})
            bridge.decide(command.proposal_id, allow=True)
            params = {"sessionId": "session", "terminalId": bridge.start(command.proposal_id)}
            item = bridge.propose_input({**params, "input": "test"})
            with self.assertRaises(ValueError):
                bridge.review_input({**params, "terminalId": "2"}, item.input_id)
            with self.assertRaisesRegex(RuntimeError, "Invalid input review"):
                bridge.review_input(params, item.input_id)
            backend.review_input.return_value = {"input_id": 5, "escaped": "evil", "bytes": 4}
            with self.assertRaisesRegex(RuntimeError, "does not match"):
                bridge.review_input(params, item.input_id)
            backend.review_input.return_value = {"input_id": 5, "escaped": r"\xZZ", "bytes": 4}
            with self.assertRaisesRegex(RuntimeError, "Invalid input review"):
                bridge.review_input(params, item.input_id)
            backend.review_input.return_value = {"input_id": 5, "escaped": "test", "bytes": 4}
            self.assertEqual(bridge.review_input(params, item.input_id), "test")
            bridge.close()

    def test_input_review_matches_unicode_backslash_and_control_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            backend = Mock()
            backend.propose_agent_with_input.return_value = {"id": 1, "status": "pending"}
            backend.inspect.return_value = {"argv": ["example"], "cwd": ".", "input_pipe": True}
            backend.start_command_with_input.return_value = {"state": "launch_requested", "proposal_id": 1}
            backend.command_status.return_value = {"state": "running"}
            backend.propose_input.return_value = {"input_id": 5, "state": "pending"}
            bridge = AcpTerminalBridge(backend, "agent", "session", Path(directory), input_pipe=True)
            command = bridge.propose({"sessionId": "session", "command": "example"})
            bridge.decide(command.proposal_id, allow=True)
            params = {"sessionId": "session", "terminalId": bridge.start(command.proposal_id)}
            item = bridge.propose_input({**params, "input": "Aé\\\x1b\n"})
            self.assertEqual(item.byte_count, 6)
            backend.review_input.return_value = {"input_id": 5, "escaped": r"A\xC3\xA9\\\x1B\n", "bytes": 6}
            self.assertEqual(bridge.review_input(params, item.input_id), r"A\xC3\xA9\\\x1B\n")
            bridge.close()

    def test_cancelled_and_timed_out_have_no_invented_exit_code(self):
        for kind in ("cancelled", "timed_out"):
            with self.subTest(kind=kind):
                status, label = AcpTerminalBridge._exit_status({"kind": kind})
                self.assertEqual(status, {"exitCode": None, "signal": None})
                self.assertEqual(label, kind)
        with self.assertRaises(RuntimeError):
            AcpTerminalBridge._exit_status({"kind": "unknown"})

    def test_kill_requires_observed_terminal_outcome(self):
        with tempfile.TemporaryDirectory() as directory:
            backend = Mock()
            backend.propose_agent.return_value = {"id": 1, "status": "approved"}
            backend.inspect.return_value = {"argv": ["example"], "cwd": "."}
            backend.start_command.return_value = {"state": "launch_requested", "proposal_id": 1}
            backend.command_status.return_value = {"state": "running"}
            bridge = AcpTerminalBridge(backend, "agent", "session", Path(directory))
            proposal = bridge.propose({"sessionId": "session", "command": "example"})
            request = {"sessionId": "session", "terminalId": bridge.start(proposal.proposal_id)}
            with self.assertRaisesRegex(RuntimeError, "could not confirm"):
                bridge.kill(request, timeout=0)
            backend.cancel_command.assert_called_once()
            backend.command_status.return_value = {"state": "finished", "outcome": {"kind": "unknown"}}
            with self.assertRaisesRegex(RuntimeError, "without an observed"):
                bridge.kill(request)
            backend.command_status.return_value = {"state": "finished", "outcome": {"kind": "start_failed", "detail": "unavailable"}}
            bridge.kill(request)  # A known failed start leaves no process to stop.
            bridge.close()

    def test_kill_accepts_observed_natural_exit_racing_cancel(self):
        with tempfile.TemporaryDirectory() as directory:
            backend = Mock()
            backend.propose_agent.return_value = {"id": 1, "status": "approved"}
            backend.inspect.return_value = {"argv": ["example"], "cwd": "."}
            backend.start_command.return_value = {"state": "launch_requested", "proposal_id": 1}
            backend.command_status.side_effect = [{"state": "running"},
                {"state": "finished", "outcome": {"kind": "exited", "detail": 7}}]
            backend.cancel_command.side_effect = TransportError("already finished")
            bridge = AcpTerminalBridge(backend, "agent", "session", Path(directory))
            proposal = bridge.propose({"sessionId": "session", "command": "example"})
            request = {"sessionId": "session", "terminalId": bridge.start(proposal.proposal_id)}
            bridge.kill(request)
            backend.cancel_command.assert_called_once()
            bridge.close()

    def test_environment_preview_is_copied_and_not_in_proposal_repr(self):
        with tempfile.TemporaryDirectory() as directory:
            backend = Mock()
            backend.capabilities = {"proposal_versions": [1, 2]}
            backend.propose_agent.return_value = {"id": 1, "status": "pending"}
            backend.inspect.return_value = {"argv": ["example"], "cwd": ".", "env_names": ["TOKEN"]}
            bridge = AcpTerminalBridge(backend, "agent", "session", Path(directory))
            params = {"sessionId": "session", "command": "example",
                      "env": [{"name": "TOKEN", "value": "fixture-secret"}]}
            proposal = bridge.propose(params)
            params["env"][0]["value"] = "changed"
            self.assertEqual(proposal.env_values, (("TOKEN", "fixture-secret"),))
            self.assertNotIn("fixture-secret", repr(proposal))
            self.assertEqual(backend.propose_agent.call_args.args[1]["version"], 2)
            self.assertEqual(backend.propose_agent.call_args.args[1]["env"][0]["value"], "fixture-secret")
            bridge.close()

    def test_ambiguous_backend_mutations_cannot_be_replayed(self):
        with tempfile.TemporaryDirectory() as directory:
            for mutation in ("decide", "start", "withdraw", "release"):
                with self.subTest(mutation=mutation):
                    backend = Mock()
                    backend.propose_agent.return_value = {"id": 1, "status": "pending"}
                    backend.inspect.return_value = {"argv": ["example"], "cwd": "."}
                    backend.start_command.return_value = {"state": "launch_requested", "proposal_id": 1}
                    backend.command_status.return_value = {"state": "finished", "outcome": {"kind": "exited", "detail": 0}}
                    bridge = AcpTerminalBridge(backend, "agent", "session", Path(directory))
                    proposal = bridge.propose({"sessionId": "session", "command": "example"})
                    if mutation in ("start", "release"):
                        bridge.decide(proposal.proposal_id, allow=True)
                    if mutation == "release":
                        terminal_id = bridge.start(proposal.proposal_id)
                        request = {"sessionId": "session", "terminalId": terminal_id}
                    operation = {
                        "decide": lambda: bridge.decide(1, allow=True),
                        "start": lambda: bridge.start(1),
                        "withdraw": lambda: bridge.withdraw(1),
                        "release": lambda: bridge.release(request),
                    }[mutation]
                    backend_method = getattr(backend, {"start": "start_command", "release": "release_command"}.get(mutation, mutation))
                    backend_method.side_effect = TransportError("reply lost")
                    before = backend_method.call_count
                    with self.assertRaises(TransportError):
                        operation()
                    with self.assertRaises(ValueError):
                        operation()
                    self.assertEqual(backend_method.call_count, before + 1)
                    bridge.close()

    def test_unconfirmed_release_is_error_and_can_be_checked_again(self):
        class Backend:
            finished = False
            releases = 0
            def propose_agent(self, session, document):
                return {"id": 1, "status": "approved"}
            def inspect(self, session, proposal_id):
                return {"argv": ["example"], "cwd": "."}
            def start_command(self, session, proposal_id):
                return {"state": "launch_requested", "proposal_id": proposal_id}
            def command_status(self, session, proposal_id):
                return {"state": "finished", "outcome": {"kind": "cancelled"}} if self.finished else {"state": "running"}
            def cancel_command(self, session, proposal_id):
                return {"state": "cancellation_requested"}
            def release_command(self, session, proposal_id):
                self.releases += 1

        with tempfile.TemporaryDirectory() as directory:
            backend = Backend()
            bridge = AcpTerminalBridge(backend, "agent", "session", Path(directory))
            proposal = bridge.propose({"sessionId": "session", "command": "example"})
            request = {"sessionId": "session", "terminalId": bridge.start(proposal.proposal_id)}
            with self.assertRaisesRegex(RuntimeError, "could not confirm"):
                bridge.release(request, timeout=0)
            self.assertEqual(backend.releases, 0)
            backend.finished = True
            bridge.release(request)
            self.assertEqual(backend.releases, 1)
            bridge.close()

    def test_exit_racing_cancel_is_checked_before_release(self):
        class Backend:
            checks = 0
            releases = 0
            def propose_agent(self, session, document):
                return {"id": 1, "status": "approved"}
            def inspect(self, session, proposal_id):
                return {"argv": ["example"], "cwd": "."}
            def start_command(self, session, proposal_id):
                return {"state": "launch_requested", "proposal_id": proposal_id}
            def command_status(self, session, proposal_id):
                self.checks += 1
                return {"state": "running"} if self.checks == 1 else {"state": "finished", "outcome": {"kind": "exited", "detail": 0}}
            def cancel_command(self, session, proposal_id):
                raise TransportError("already finished")
            def release_command(self, session, proposal_id):
                self.releases += 1

        with tempfile.TemporaryDirectory() as directory:
            backend = Backend()
            bridge = AcpTerminalBridge(backend, "agent", "session", Path(directory))
            proposal = bridge.propose({"sessionId": "session", "command": "example"})
            request = {"sessionId": "session", "terminalId": bridge.start(proposal.proposal_id)}
            bridge.release(request)
            self.assertEqual(backend.checks, 2)
            self.assertEqual(backend.releases, 1)
            bridge.close()

    def test_release_rejects_unknown_and_malformed_outcomes_but_accepts_failed_start(self):
        with tempfile.TemporaryDirectory() as directory:
            backend = Mock()
            backend.propose_agent.return_value = {"id": 1, "status": "approved"}
            backend.inspect.return_value = {"argv": ["example"], "cwd": "."}
            backend.start_command.return_value = {"state": "launch_requested", "proposal_id": 1}
            bridge = AcpTerminalBridge(backend, "agent", "session", Path(directory))
            proposal = bridge.propose({"sessionId": "session", "command": "example"})
            request = {"sessionId": "session", "terminalId": bridge.start(proposal.proposal_id)}
            for outcome in ({"kind": "unknown"}, None, {"kind": "start_failed", "detail": None}):
                backend.command_status.return_value = {"state": "finished", "outcome": outcome}
                with self.subTest(outcome=outcome), self.assertRaises(RuntimeError):
                    bridge.release(request)
                backend.release_command.assert_not_called()
            backend.command_status.return_value = {"state": "finished", "outcome": {"kind": "start_failed", "detail": "unavailable"}}
            bridge.release(request)
            backend.release_command.assert_called_once()
            bridge.close()


@unittest.skipUnless(os.name == "nt" and os.environ.get("COFAI_RUST_BACKEND_TEST"),
                     "Windows Rust backend executable not configured")
class AcpTerminalIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.backend = RustCommandBackend(Path(os.environ["COFAI_RUST_BACKEND_TEST"]), self.root)
        self.backend.start()
        self.backend.open_session("engineer")
        self.bridge = AcpTerminalBridge(self.backend, "engineer", "provider-one", self.root)

    def tearDown(self):
        self.bridge.close()
        self.backend.close()
        self.temp.cleanup()

    def test_explicit_pipe_bridge_binds_approval_to_real_process(self):
        self.bridge.close()
        self.bridge = AcpTerminalBridge(self.backend, "engineer", "provider-one", self.root, input_pipe=True)
        params = {"sessionId": "provider-one", "command": sys.executable,
                  "args": ["-u", "-c", "import sys; print('accepted' if sys.stdin.readline()=='hello\\n' else 'bad',flush=True)"]}
        proposal = self.bridge.propose(params)
        self.assertEqual(proposal.status, "pending")
        self.assertTrue(proposal.input_pipe)
        self.assertTrue(self.backend.inspect("engineer", proposal.proposal_id)["input_pipe"])
        with self.assertRaises(ValueError):
            self.bridge.start(proposal.proposal_id)
        self.bridge.decide(proposal.proposal_id, allow=True)
        terminal = self.bridge.start(proposal.proposal_id)
        deadline = time.monotonic() + 8
        while self.backend.command_status("engineer", proposal.proposal_id)["state"] != "running":
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.02)
        params = {"sessionId": "provider-one", "terminalId": terminal}
        large = self.bridge.propose_input({**params, "input": "\x00" * 8192})
        self.assertEqual(self.bridge.review_input(params, large.input_id), r"\x00" * 8192)
        self.bridge.withdraw_input(params, large.input_id)
        self.bridge.acknowledge_input(params, large.input_id)
        request = self.bridge.propose_input({**params, "input": "hello\n"})
        self.assertEqual(request.status, "pending")
        input_id = request.input_id
        self.assertEqual(self.bridge.review_input(params, input_id), r"hello\n")
        with self.assertRaises(ValueError):
            self.bridge.send_input(params, input_id)
        with self.assertRaises(ValueError):
            self.bridge.review_input({**params, "sessionId": "other"}, input_id)
        self.bridge.decide_input(params, input_id, allow=True)
        self.assertEqual(self.bridge.send_input(params, input_id), "queued")
        result = self.bridge.wait_for_exit(params)
        self.assertEqual(result["exitCode"], 0)
        self.assertEqual(self.bridge.input_status(params, input_id), "pipe_written")
        self.assertIn("accepted", self.bridge.output(params)["output"])
        self.bridge.acknowledge_input(params, input_id)
        self.bridge.release(params)

    def test_approval_output_and_session_ownership(self):
        marker = self.root / "marker"
        program = "import pathlib,sys; pathlib.Path(sys.argv[1]).write_text('ran'); print('hello'); print('warning',file=sys.stderr)"
        params = {"sessionId": "provider-one", "command": sys.executable,
                  "args": ["-c", program, str(marker)], "outputByteLimit": 4096}
        proposed = self.bridge.propose(params)
        self.assertEqual(proposed.status, "pending")
        with self.assertRaises(ValueError):
            self.bridge.start(proposed.proposal_id)
        self.assertFalse(marker.exists())
        self.bridge.decide(proposed.proposal_id, allow=True)
        terminal_id = self.bridge.start(proposed.proposal_id)
        request = {"sessionId": "provider-one", "terminalId": terminal_id}
        with self.assertRaises(ValueError):
            self.bridge.output({**request, "sessionId": "other"})
        self.assertEqual(self.bridge.wait_for_exit(request), {"exitCode": 0, "signal": None})
        result = self.bridge.output(request)
        self.assertIn("hello", result["output"])
        self.assertIn("warning", result["output"])
        self.assertFalse(result["truncated"])
        self.assertEqual(result["exitStatus"]["exitCode"], 0)
        self.assertEqual(marker.read_text(), "ran")
        self.bridge.release(request)
        with self.assertRaises(ValueError):
            self.bridge.output(request)

    def test_withdrawal_revokes_only_the_selected_unstarted_proposal(self):
        params = {"sessionId": "provider-one", "command": sys.executable,
                  "args": ["-c", "print('should not run')"]}
        pending = self.bridge.propose(params)
        other = self.bridge.propose(params)
        self.backend.open_session("reviewer")
        with self.assertRaises(TransportError):
            self.backend.withdraw("reviewer", pending.proposal_id)
        self.bridge.decide(pending.proposal_id, allow=True)
        self.bridge.withdraw(pending.proposal_id)
        with self.assertRaises(ValueError):
            self.bridge.start(pending.proposal_id)
        self.assertEqual(self.backend.inspect("engineer", other.proposal_id)["status"], "pending")
        self.bridge.withdraw(other.proposal_id)
        self.assertIn("withdrawn", [event["action"] for event in self.backend.audit("engineer")["events"]])

    def test_limits_denial_and_cancellation(self):
        params = {"sessionId": "provider-one", "command": sys.executable,
                  "args": ["-c", "print('abcdefghij')"], "outputByteLimit": 4}
        with self.assertRaises(ValueError):
            self.bridge.propose({**params, "env": [{"name": "A"}]})
        with self.assertRaisesRegex(ValueError, "Interactive"):
            self.bridge.propose({**params, "interactive": True})
        self.backend.set_permissions("engineer", "user-only")
        self.assertEqual(self.bridge.propose(params).status, "denied")
        self.backend.set_permissions("engineer", "automatic")
        proposed = self.bridge.propose(params)
        self.assertEqual(proposed.status, "approved")
        request = {"sessionId": "provider-one", "terminalId": self.bridge.start(proposed.proposal_id)}
        self.bridge.wait_for_exit(request)
        output = self.bridge.output(request)
        self.assertEqual(output["output"], "abcd")
        self.assertTrue(output["truncated"])
        self.bridge.release(request)

        slow = self.bridge.propose({**params, "args": ["-c", "import time; print('ready',flush=True); time.sleep(30)"]})
        request = {"sessionId": "provider-one", "terminalId": self.bridge.start(slow.proposal_id)}
        deadline = time.monotonic() + 15
        while not self.bridge.output(request)["output"] and time.monotonic() < deadline:
            time.sleep(0.02)
        self.bridge.kill(request)
        self.assertEqual(self.bridge.wait_for_exit(request), {"exitCode": None, "signal": None,
                                                             "_meta": {"cofai": {"outcome": "cancelled"}}})
        final_output = self.bridge.output(request)
        self.assertEqual(final_output["output"], "read")
        self.assertEqual(final_output["exitStatus"], {"exitCode": None, "signal": None})
        self.assertEqual(final_output["_meta"]["cofai"]["outcome"], "cancelled")
        self.bridge.release(request)

    def test_release_stops_a_running_command_before_releasing_resources(self):
        marker = self.root / "should-not-exist"
        program = "import pathlib,sys,time; print('ready',flush=True); time.sleep(30); pathlib.Path(sys.argv[1]).write_text('late')"
        self.backend.set_permissions("engineer", "automatic")
        proposal = self.bridge.propose({"sessionId": "provider-one", "command": sys.executable,
                                        "args": ["-c", program, str(marker)]})
        request = {"sessionId": "provider-one", "terminalId": self.bridge.start(proposal.proposal_id)}
        deadline = time.monotonic() + 15
        while "ready" not in self.bridge.output(request)["output"] and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertIn("ready", self.bridge.output(request)["output"])
        self.bridge.release(request)
        self.assertFalse(marker.exists())
        self.assertIn("cancelled", [event["action"] for event in self.backend.audit("engineer")["events"]])
        with self.assertRaises(ValueError):
            self.bridge.output(request)

