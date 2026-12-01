"""Exercise ACP callbacks through the hub and real Rust backend, not an AI service."""
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from companion_cli.hub.providers import Provider
from companion_cli.hub.terminal import Hub

INPUT_FIXTURE = r'''import json,sys
python = sys.argv[1]
prompt = None
def send(message):
    print(json.dumps({'jsonrpc':'2.0', **message}), flush=True)
for line in sys.stdin:
    msg=json.loads(line); method=msg.get('method'); ident=msg.get('id')
    if method=='initialize':
        assert msg['params']['clientCapabilities']=={'terminal':True,'_meta':{'kiro':{'terminalInput':True}}}
        send({'id':ident,'result':{'protocolVersion':1,'agentCapabilities':{}}})
    elif method=='session/new':
        send({'id':ident,'result':{'sessionId':'s'}})
    elif method=='session/prompt':
        prompt=ident
        program="import sys; print('accepted' if len(sys.stdin.readline())==15 else 'bad',flush=True)"
        send({'id':'create','method':'terminal/create','params':{'sessionId':'s','command':python,'args':['-u','-c',program]}})
    elif ident=='create':
        if 'error' in msg: raise RuntimeError('create denied')
        terminal=msg['result']['terminalId']
        send({'id':'write','method':'_kiro/terminal/write','params':{'sessionId':'s','terminalId':terminal,'input':'fixture-secret\n'}})
    elif ident=='write':
        if 'error' in msg: raise RuntimeError('write denied')
        send({'id':'wait','method':'terminal/wait_for_exit','params':{'sessionId':'s','terminalId':terminal}})
    elif ident=='wait':
        send({'id':'output','method':'terminal/output','params':{'sessionId':'s','terminalId':terminal}})
    elif ident=='output':
        send({'method':'session/update','params':{'sessionId':'s','update':{'sessionUpdate':'agent_message_chunk','content':{'type':'text','text':msg['result']['output']}}}})
        send({'id':'release','method':'terminal/release','params':{'sessionId':'s','terminalId':terminal}})
    elif ident=='release':
        send({'id':prompt,'result':{'stopReason':'end_turn'}})
'''


@unittest.skipUnless(os.name == "nt" and os.environ.get("COFAI_RUST_BACKEND_TEST"), "Windows Rust backend executable not configured")
class InputApprovalHubIntegrationTests(unittest.TestCase):
    def test_malformed_versioned_input_result_stops_session_without_delivery_or_retry(self):
        from companion_cli.hub.rust_command_backend import RustCommandBackend
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            marker = root / "input-delivered"
            fixture = root / "bad_input_result_fixture.py"
            program = ("import pathlib,sys; value=sys.stdin.readline(); "
                       f"pathlib.Path({str(marker)!r}).write_text('delivered') if value else None")
            original_program = "program=\"import sys; print('accepted' if len(sys.stdin.readline())==15 else 'bad',flush=True)\""
            script = INPUT_FIXTURE.replace(original_program, f"program={program!r}")
            self.assertNotEqual(script, INPUT_FIXTURE)
            fixture.write_text(script, encoding="utf-8")
            provider = Provider("fixture", sys.executable, "acp", (str(fixture), sys.executable))
            observer_script = root / "observer_fixture.py"
            observer_script.write_text('''import json,sys
for line in sys.stdin:
 m=json.loads(line); method=m.get("method")
 if method=="initialize": result={"protocolVersion":1,"agentCapabilities":{}}
 elif method=="session/new": result={"sessionId":"observer"}
 elif method=="session/prompt":
  print(json.dumps({"method":"session/update","params":{"sessionId":"observer","update":{"sessionUpdate":"agent_message_chunk","content":{"type":"text","text":"observer still works"}}}}),flush=True)
  result={"stopReason":"end_turn"}
 else: continue
 print(json.dumps({"id":m["id"],"result":result}),flush=True)
''', encoding="utf-8")
            observer_provider = Provider("observer", sys.executable, "acp", (str(observer_script),))
            hub = Hub(root, command_backend_executable=Path(os.environ["COFAI_RUST_BACKEND_TEST"]))
            original_call = RustCommandBackend._call
            proposals = []
            def corrupt_result(backend, method, params):
                result = original_call(backend, method, params)
                if method == "experimental.input.propose":
                    proposals.append(params)
                    return {**result, "version": 2}
                return result
            def wait_for(predicate):
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    hub.poll()
                    if predicate(): return
                    time.sleep(.02)
                self.fail(f"Timed out; notice={hub.notice}, lines={list(hub.lines.get('engineer', []))}")
            try:
                with patch("companion_cli.hub.terminal.load_providers", return_value={"fixture": provider, "observer": observer_provider}), \
                     patch("companion_cli.hub.terminal.load_provider_homes", return_value={}), \
                     patch.object(RustCommandBackend, "_call", corrupt_result):
                    self.assertTrue(hub.submit("/agent new fixture engineer --terminal-input"), hub.notice)
                    wait_for(lambda: hub.manager.sessions["engineer"].status == "ready")
                    session = hub.manager.sessions["engineer"]
                    backend = hub._get_command_backend("engineer", session)
                    process = backend.transport.process
                    self.assertTrue(hub.submit("/agent new observer watcher"), hub.notice)
                    wait_for(lambda: hub.manager.sessions["watcher"].status == "ready")
                    self.assertTrue(hub.submit("/agent select engineer"), hub.notice)
                    self.assertTrue(hub.submit("run test"), hub.notice)
                    wait_for(lambda: bool(session.approvals))
                    command = next(iter(session.approvals.values()))
                    handle = next(h for h, (_, _, item) in hub._request_handles.items() if item is command)
                    self.assertTrue(hub.submit(f"/approve {handle} allow"), hub.notice)
                    wait_for(lambda: session.status in {"error", "disconnected"})
                    wait_for(lambda: process.poll() is not None)
                    wait_for(lambda: any("Terminal input request failed; outcome may be unknown" in line
                                         for line in hub.lines["engineer"]))
                    self.assertEqual(len(proposals), 1)
                    self.assertEqual(proposals[0]["version"], 1)
                    self.assertFalse(session.approvals)
                    self.assertFalse(marker.exists())
                    self.assertNotIn("fixture-secret", str(hub.activity))
                    self.assertNotIn("fixture-secret", str(hub.lines["engineer"]))
                    self.assertTrue(any("engineer: error" in line for line in hub._inbox_entries()))
                    self.assertEqual(hub.manager.sessions["watcher"].status, "ready")
                    self.assertTrue(hub.submit("/agent select watcher"), hub.notice)
                    self.assertTrue(hub.submit("check isolation"), hub.notice)
                    wait_for(lambda: hub.responses.get("watcher") == "observer still works")
                    self.assertEqual(hub.manager.sessions["watcher"].status, "ready")
            finally:
                hub.close()

    def test_provider_kill_clears_pending_input_approval(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture = root / "input_kill_fixture.py"
            script = INPUT_FIXTURE.replace("    elif ident=='write':", "    elif method=='fixture/kill':\n        send({'id':'kill','method':'terminal/kill','params':{'sessionId':'s','terminalId':terminal}})\n    elif ident=='kill':\n        send({'id':'release','method':'terminal/release','params':{'sessionId':'s','terminalId':terminal}})\n    elif ident=='write':")
            script = script.replace("if 'error' in msg: raise RuntimeError('write denied')", "if 'error' in msg: continue")
            fixture.write_text(script, encoding="utf-8")
            provider = Provider("fixture", sys.executable, "acp", (str(fixture), sys.executable))
            hub = Hub(root, command_backend_executable=Path(os.environ["COFAI_RUST_BACKEND_TEST"]))
            def wait_for(predicate):
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    hub.poll()
                    if predicate(): return
                    time.sleep(0.02)
                self.fail(f"Timed out; notice={hub.notice}, lines={list(hub.lines.get('engineer', []))}")
            try:
                with patch("companion_cli.hub.terminal.load_providers", return_value={"fixture": provider}), \
                     patch("companion_cli.hub.terminal.load_provider_homes", return_value={}):
                    self.assertTrue(hub.submit("/agent new fixture engineer --terminal-input"), hub.notice)
                    wait_for(lambda: hub.manager.sessions["engineer"].status == "ready")
                    self.assertTrue(hub.submit("run test"), hub.notice)
                    wait_for(lambda: bool(hub.manager.sessions["engineer"].approvals))
                    command = next(iter(hub.manager.sessions["engineer"].approvals.values()))
                    handle = next(h for h, (_, _, item) in hub._request_handles.items() if item is command)
                    self.assertTrue(hub.submit(f"/approve {handle} allow"), hub.notice)
                    wait_for(lambda: any(r.get("method") == "_kiro/terminal/write" for r in hub.manager.sessions["engineer"].approvals.values()))
                    input_request = next(iter(hub.manager.sessions["engineer"].approvals.values()))
                    input_handle = next(h for h, (_, _, item) in hub._request_handles.items() if item is input_request)
                    hub.manager.sessions["engineer"].adapter.transport.notify("fixture/kill", {})
                    wait_for(lambda: hub.manager.sessions["engineer"].status in {"ready", "error", "disconnected"})
                    self.assertEqual(hub.manager.sessions["engineer"].status, "ready")
                    self.assertFalse(hub.manager.sessions["engineer"].approvals)
                    self.assertFalse(hub.submit(f"/approve {input_handle} allow"))
                    self.assertTrue(any("Pending terminal input withdrawn" in line for line in hub.lines["engineer"]))
                    self.assertNotIn("fixture-secret", str(hub.activity))
            finally:
                hub.close()

    def test_user_only_input_policy_denies_write_after_command_start(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture = root / "input_user_only_fixture.py"
            needle = "send({'id':'write','method':'_kiro/terminal/write','params':{'sessionId':'s','terminalId':terminal,'input':'fixture-secret\\n'}})"
            gated = "send({'method':'session/update','params':{'sessionId':'s','update':{'sessionUpdate':'agent_message_chunk','content':{'type':'text','text':'awaiting-policy'}}}})"
            script = INPUT_FIXTURE.replace(needle, gated).replace("    elif ident=='write':", "    elif method=='fixture/continue':\n        " + needle + "\n    elif ident=='write':")
            script = script.replace("if 'error' in msg: raise RuntimeError('write denied')",
                "if 'error' in msg:\n            send({'id':'release','method':'terminal/release','params':{'sessionId':'s','terminalId':terminal}})\n            continue")
            self.assertNotEqual(script, INPUT_FIXTURE)
            fixture.write_text(script, encoding="utf-8")
            provider = Provider("fixture", sys.executable, "acp", (str(fixture), sys.executable))
            hub = Hub(root, command_backend_executable=Path(os.environ["COFAI_RUST_BACKEND_TEST"]))
            def wait_for(predicate):
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    hub.poll()
                    if predicate(): return
                    time.sleep(0.02)
                self.fail(f"Timed out; notice={hub.notice}, lines={list(hub.lines.get('engineer', []))}")
            try:
                with patch("companion_cli.hub.terminal.load_providers", return_value={"fixture": provider}), \
                     patch("companion_cli.hub.terminal.load_provider_homes", return_value={}):
                    self.assertTrue(hub.submit("/agent new fixture engineer --terminal-input"), hub.notice)
                    wait_for(lambda: hub.manager.sessions["engineer"].status == "ready")
                    self.assertTrue(hub.submit("run test"), hub.notice)
                    wait_for(lambda: bool(hub.manager.sessions["engineer"].approvals))
                    command = next(iter(hub.manager.sessions["engineer"].approvals.values()))
                    handle = next(h for h, (_, _, item) in hub._request_handles.items() if item is command)
                    self.assertTrue(hub.submit(f"/approve {handle} allow"), hub.notice)
                    wait_for(lambda: "awaiting-policy" in hub.current_response["engineer"])
                    self.assertTrue(hub.submit("/agent permissions user-only"), hub.notice)
                    wait_for(lambda: "engineer" not in hub._command_pending)
                    hub.manager.sessions["engineer"].adapter.transport.notify("fixture/continue", {})
                    wait_for(lambda: any("Agent terminal input denied by user-only policy" in line for line in hub.lines["engineer"]))
                    wait_for(lambda: hub.manager.sessions["engineer"].status == "ready")
                    self.assertFalse(hub.manager.sessions["engineer"].approvals)
                    self.assertNotIn("fixture-secret", str(hub.activity))
                    self.assertNotIn("accepted", hub.responses["engineer"])
            finally:
                hub.close()

    def test_automatic_input_policy_reports_pipe_delivery_without_content(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture = root / "input_auto_fixture.py"
            fixture.write_text(INPUT_FIXTURE, encoding="utf-8")
            provider = Provider("fixture", sys.executable, "acp", (str(fixture), sys.executable))
            hub = Hub(root, command_backend_executable=Path(os.environ["COFAI_RUST_BACKEND_TEST"]))
            def wait_for(predicate):
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    hub.poll()
                    if predicate(): return
                    time.sleep(0.02)
                self.fail(f"Timed out; notice={hub.notice}, lines={list(hub.lines.get('engineer', []))}")
            try:
                with patch("companion_cli.hub.terminal.load_providers", return_value={"fixture": provider}), \
                     patch("companion_cli.hub.terminal.load_provider_homes", return_value={}):
                    self.assertTrue(hub.submit("/agent new fixture engineer --terminal-input"), hub.notice)
                    wait_for(lambda: hub.manager.sessions["engineer"].status == "ready")
                    self.assertTrue(hub.submit("/agent permissions automatic"), hub.notice)
                    wait_for(lambda: "engineer" not in hub._command_pending)
                    self.assertTrue(hub.submit("run test"), hub.notice)
                    wait_for(lambda: "accepted" in hub.responses["engineer"])
                    wait_for(lambda: any("Agent terminal input accepted by pipe" in line for line in hub.lines["engineer"]))
                    self.assertTrue(any("Agent terminal input approved by automatic policy" in line for line in hub.lines["engineer"]))
                    self.assertFalse(hub.manager.sessions["engineer"].approvals)
                    self.assertNotIn("fixture-secret", str(hub.lines["engineer"]))
                    self.assertNotIn("fixture-secret", str(hub.activity))
                    backend = hub._get_command_backend("engineer", hub.manager.sessions["engineer"])
                    events = backend.audit("engineer")["events"]
                    delivered = next(event for event in events if event["action"] == "input_pipe_written")
                    started = next(event for event in events if event["action"] == "started")
                    self.assertEqual(delivered["command_id"], started["proposal_id"])
                    # Both counters start at one, but they identify different kinds of event.
                    self.assertEqual(delivered["proposal_id"], started["proposal_id"])
                    self.assertNotIn("fixture-secret", str(events))
                    self.assertTrue(hub.submit("/agent audit"), hub.notice)
                    wait_for(lambda: "engineer" not in hub._command_pending)
                    audit_text = "\n".join(hub.lines["engineer"])
                    self.assertIn(f"Command input pipe enabled | command id: {started['proposal_id']}", audit_text)
                    self.assertIn(f"input id: {delivered['proposal_id']} | command id: {started['proposal_id']}", audit_text)
                    self.assertNotIn("fixture-secret", audit_text)
            finally:
                hub.close()

    def test_cancelled_input_and_terminal_release_can_race(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture = root / "input_cancel_release_fixture.py"
            needle = "send({'id':'write','method':'_kiro/terminal/write','params':{'sessionId':'s','terminalId':terminal,'input':'fixture-secret\\n'}})"
            addition = needle + "\n        send({'method':'$/cancel_request','params':{'requestId':'write'}})\n        send({'id':'release','method':'terminal/release','params':{'sessionId':'s','terminalId':terminal}})"
            script = INPUT_FIXTURE.replace(needle, addition)
            self.assertNotEqual(script, INPUT_FIXTURE)
            fixture.write_text(script, encoding="utf-8")
            provider = Provider("fixture", sys.executable, "acp", (str(fixture), sys.executable))
            hub = Hub(root, command_backend_executable=Path(os.environ["COFAI_RUST_BACKEND_TEST"]))
            def wait_for(predicate):
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    hub.poll()
                    if predicate(): return
                    time.sleep(0.02)
                self.fail(f"Timed out; notice={hub.notice}, lines={list(hub.lines.get('engineer', []))}")
            try:
                with patch("companion_cli.hub.terminal.load_providers", return_value={"fixture": provider}), \
                     patch("companion_cli.hub.terminal.load_provider_homes", return_value={}):
                    self.assertTrue(hub.submit("/agent new fixture engineer --terminal-input"), hub.notice)
                    wait_for(lambda: hub.manager.sessions["engineer"].status == "ready")
                    self.assertTrue(hub.submit("run test"), hub.notice)
                    wait_for(lambda: any(r.get("method") == "terminal/create" for r in hub.manager.sessions["engineer"].approvals.values()))
                    command = next(iter(hub.manager.sessions["engineer"].approvals.values()))
                    handle = next(h for h, (_, _, item) in hub._request_handles.items() if item is command)
                    self.assertTrue(hub.submit(f"/approve {handle} allow"), hub.notice)
                    wait_for(lambda: hub.manager.sessions["engineer"].status in {"ready", "error", "disconnected"})
                    self.assertEqual(hub.manager.sessions["engineer"].status, "ready")
                    self.assertNotIn("fixture-secret", str(hub.lines["engineer"]))
                    self.assertNotIn("accepted", hub.responses["engineer"])
            finally:
                hub.close()

    def test_provider_cancelled_input_is_withdrawn_without_delivery(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture = root / "input_cancel_fixture.py"
            needle = "send({'id':'write','method':'_kiro/terminal/write','params':{'sessionId':'s','terminalId':terminal,'input':'fixture-secret\\n'}})"
            addition = needle + "\n        send({'method':'$/cancel_request','params':{'requestId':'write'}})\n        send({'id':prompt,'result':{'stopReason':'end_turn'}})"
            script = INPUT_FIXTURE.replace(needle, addition)
            self.assertNotEqual(script, INPUT_FIXTURE)
            fixture.write_text(script, encoding="utf-8")
            provider = Provider("fixture", sys.executable, "acp", (str(fixture), sys.executable))
            hub = Hub(root, command_backend_executable=Path(os.environ["COFAI_RUST_BACKEND_TEST"]))
            def wait_for(predicate):
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    hub.poll()
                    if predicate(): return
                    time.sleep(0.02)
                self.fail(f"Timed out; notice={hub.notice}, lines={list(hub.lines.get('engineer', []))}")
            try:
                with patch("companion_cli.hub.terminal.load_providers", return_value={"fixture": provider}), \
                     patch("companion_cli.hub.terminal.load_provider_homes", return_value={}):
                    self.assertTrue(hub.submit("/agent new fixture engineer --terminal-input"), hub.notice)
                    wait_for(lambda: hub.manager.sessions["engineer"].status == "ready")
                    self.assertTrue(hub.submit("run test"), hub.notice)
                    wait_for(lambda: any(r.get("method") == "terminal/create" for r in hub.manager.sessions["engineer"].approvals.values()))
                    command = next(iter(hub.manager.sessions["engineer"].approvals.values()))
                    handle = next(h for h, (_, _, item) in hub._request_handles.items() if item is command)
                    self.assertTrue(hub.submit(f"/approve {handle} allow"), hub.notice)
                    wait_for(lambda: hub.manager.sessions["engineer"].status == "ready")
                    coordinator = hub.manager.sessions["engineer"].terminal_coordinator
                    wait_for(lambda: not coordinator._requests)
                    self.assertFalse(hub.manager.sessions["engineer"].approvals)
                    self.assertNotIn("fixture-secret", str(hub.lines["engineer"]))
                    self.assertNotIn("accepted", hub.responses["engineer"])
                    backend = hub._command_backends["engineer"][1]
                    actions = [event["action"] for event in backend.audit("engineer")["events"]]
                    self.assertNotIn("input_pipe_written", actions)
                    if "input_requested" in actions:
                        self.assertIn("input_withdrawn", actions)
            finally:
                hub.close()

    def test_denied_input_does_not_reach_child(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture = root / "input_denial_fixture.py"
            script = INPUT_FIXTURE.replace("if 'error' in msg: raise RuntimeError('write denied')",
                "if 'error' in msg:\n            send({'id':'release','method':'terminal/release','params':{'sessionId':'s','terminalId':terminal}})\n            continue")
            fixture.write_text(script, encoding="utf-8")
            provider = Provider("fixture", sys.executable, "acp", (str(fixture), sys.executable))
            hub = Hub(root, command_backend_executable=Path(os.environ["COFAI_RUST_BACKEND_TEST"]))
            def wait_for(predicate):
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    hub.poll()
                    if predicate(): return
                    time.sleep(0.02)
                self.fail(f"Timed out; notice={hub.notice}, lines={list(hub.lines.get('engineer', []))}")
            try:
                with patch("companion_cli.hub.terminal.load_providers", return_value={"fixture": provider}), \
                     patch("companion_cli.hub.terminal.load_provider_homes", return_value={}):
                    self.assertTrue(hub.submit("/agent new fixture engineer --terminal-input"), hub.notice)
                    wait_for(lambda: hub.manager.sessions["engineer"].status == "ready")
                    self.assertTrue(hub.submit("run test"), hub.notice)
                    wait_for(lambda: any(r.get("method") == "terminal/create" for r in hub.manager.sessions["engineer"].approvals.values()))
                    command = next(iter(hub.manager.sessions["engineer"].approvals.values()))
                    handle = next(h for h, (_, _, item) in hub._request_handles.items() if item is command)
                    self.assertTrue(hub.submit(f"/approve {handle} allow"), hub.notice)
                    wait_for(lambda: any(r.get("method") == "_kiro/terminal/write" for r in hub.manager.sessions["engineer"].approvals.values()))
                    message = next(iter(hub.manager.sessions["engineer"].approvals.values()))
                    handle = next(h for h, (_, _, item) in hub._request_handles.items() if item is message)
                    self.assertTrue(hub.submit(f"/approve {handle} deny"), hub.notice)
                    wait_for(lambda: hub.manager.sessions["engineer"].status == "ready")
                    wait_for(lambda: any("Agent terminal input denied by user" in line for line in hub.lines["engineer"]))
                    self.assertNotIn("accepted", hub.responses["engineer"])
                    self.assertNotIn("fixture-secret", str(hub.activity))
            finally:
                hub.close()

    def test_opt_in_kiro_protocol_routes_reviewed_input_end_to_end(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            name = "Möss Scout " + "x" * 50
            fixture = root / "input_fixture.py"
            fixture.write_text(INPUT_FIXTURE, encoding="utf-8")
            provider = Provider("fixture", sys.executable, "acp", (str(fixture), sys.executable))
            hub = Hub(root, command_backend_executable=Path(os.environ["COFAI_RUST_BACKEND_TEST"]))
            def wait_for(predicate):
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    hub.poll()
                    if predicate(): return
                    time.sleep(0.02)
                self.fail(f"Timed out; notice={hub.notice}, lines={list(hub.lines.get(name, []))}")
            try:
                with patch("companion_cli.hub.terminal.load_providers", return_value={"fixture": provider}), \
                     patch("companion_cli.hub.terminal.load_provider_homes", return_value={}):
                    self.assertTrue(hub.submit(f'/agent new fixture "{name}" --terminal-input'), hub.notice)
                    wait_for(lambda: hub.manager.sessions[name].status == "ready")
                    self.assertTrue(hub.submit("run test"), hub.notice)
                    wait_for(lambda: any(r.get("method") == "terminal/create" for r in hub.manager.sessions[name].approvals.values()))
                    command = next(iter(hub.manager.sessions[name].approvals.values()))
                    self.assertEqual(command["_cofai_command_preview"]["stdin"], "writable pipe")
                    handle = next(h for h, (_, _, item) in hub._request_handles.items() if item is command)
                    self.assertTrue(hub.submit(f"/approve {handle} allow"), hub.notice)
                    wait_for(lambda: any(r.get("method") == "_kiro/terminal/write" for r in hub.manager.sessions[name].approvals.values()))
                    self.assertNotIn("fixture-secret", str(hub.lines[name]))
                    message = next(iter(hub.manager.sessions[name].approvals.values()))
                    handle = next(h for h, (_, _, item) in hub._request_handles.items() if item is message)
                    self.assertTrue(hub.submit(f"/request {handle}"), hub.notice)
                    self.assertIn("fixture-secret", str(hub.lines[name]))
                    self.assertTrue(hub.submit(f"/approve {handle} allow"), hub.notice)
                    wait_for(lambda: "accepted" in hub.responses[name])
                    wait_for(lambda: hub.manager.sessions[name].status == "ready")
                    wait_for(lambda: any("Agent terminal input accepted by pipe" in line for line in hub.lines[name]))
                    self.assertTrue(any("Agent terminal input approved by user" in line for line in hub.lines[name]))
                    self.assertNotIn("fixture-secret", str(hub.activity))
            finally:
                hub.close()

    def test_review_and_allow_input_through_hub_with_real_backend(self):
        import threading
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.acp_terminal import AcpTerminalBridge
        from companion_cli.hub.manager import Session
        from companion_cli.hub.rust_command_backend import RustCommandBackend

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            backend = RustCommandBackend(Path(os.environ["COFAI_RUST_BACKEND_TEST"]), root)
            backend.start()
            backend.open_session("engineer")
            bridge = AcpTerminalBridge(backend, "engineer", "s", root, input_pipe=True)
            response, replied = [], threading.Event()
            def respond(request_id, request, *, result=None, error=None):
                response.append((result, error)); replied.set()
            adapter = SimpleNamespace(session_id="s", terminal_request_cancelled=lambda _: False,
                                      respond_terminal=respond, close=lambda: None)
            hub = Hub(root)
            session = Session("engineer", adapter, "kiro", status="ready")
            hub.manager.sessions["engineer"] = session
            hub.lines["engineer"] = deque()
            try:
                command = bridge.propose({"sessionId": "s", "command": sys.executable,
                    "args": ["-u", "-c", "import sys; print('accepted' if sys.stdin.readline()=='fixture-secret\\n' else 'bad',flush=True)"]})
                bridge.decide(command.proposal_id, allow=True)
                terminal_id = bridge.start(command.proposal_id)
                deadline = time.monotonic() + 8
                while backend.command_status("engineer", command.proposal_id)["state"] != "running":
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(0.02)
                with patch.object(hub, "_get_command_backend", return_value=backend), \
                     patch("companion_cli.hub.terminal.AcpTerminalBridge", return_value=bridge):
                    coordinator = hub._terminal_coordinator(session)
                    session.terminal_coordinator = coordinator
                    message = {"id": "write", "method": "_kiro/terminal/write",
                        "params": {"sessionId": "s", "terminalId": terminal_id, "input": "fixture-secret\n"}}
                    coordinator.submit(message)
                    while not session.approvals:
                        self.assertLess(time.monotonic(), deadline)
                        hub.poll(); time.sleep(0.02)
                    hub.poll()
                    self.assertNotIn("fixture-secret", str(hub.lines["engineer"]))
                    handle = next(iter(hub._request_handles))
                    self.assertTrue(hub.submit(f"/request {handle}"))
                    self.assertIn("fixture-secret", str(hub.lines["engineer"]))
                    self.assertTrue(hub.submit(f"/approve {handle} allow"))
                    self.assertTrue(replied.wait(5))
                    self.assertEqual(response, [({}, None)])
                    params = {"sessionId": "s", "terminalId": terminal_id}
                    self.assertEqual(bridge.wait_for_exit(params)["exitCode"], 0)
                    self.assertIn("accepted", bridge.output(params)["output"])
                    self.assertNotIn("fixture-secret", str(hub.activity))
                    bridge.release(params)
            finally:
                hub.close()
                backend.close()


FIXTURE = r'''import json,sys
marker, python = sys.argv[1:]
prompt_id = None
def send(message):
    print(json.dumps({'jsonrpc':'2.0', **message}), flush=True)
for line in sys.stdin:
    message=json.loads(line)
    method=message.get('method')
    if method=='initialize':
        assert message['params']['clientCapabilities'].get('terminal') is True
        send({'id':message['id'],'result':{'protocolVersion':1,'agentCapabilities':{}}})
    elif method=='session/new':
        send({'id':message['id'],'result':{'sessionId':'s'}})
    elif method=='session/prompt':
        prompt_id=message['id']
        program="import pathlib,sys; pathlib.Path(sys.argv[1]).write_text('ran'); print('fixture result')"
        send({'id':'create','method':'terminal/create','params':{'sessionId':'s','command':python,'args':['-c',program,marker]}})
    elif message.get('id')=='create':
        if 'error' in message:
            send({'id':prompt_id,'result':{'stopReason':'end_turn'}})
        else:
            terminal_id=message['result']['terminalId']
            send({'id':'wait','method':'terminal/wait_for_exit','params':{'sessionId':'s','terminalId':terminal_id}})
    elif message.get('id')=='wait':
        send({'id':'output','method':'terminal/output','params':{'sessionId':'s','terminalId':terminal_id}})
    elif message.get('id')=='output':
        output=message['result']['output']
        send({'method':'session/update','params':{'sessionId':'s','update':{'sessionUpdate':'agent_message_chunk','content':{'type':'text','text':output}}}})
        send({'id':'release','method':'terminal/release','params':{'sessionId':'s','terminalId':terminal_id}})
    elif message.get('id')=='release':
        send({'id':prompt_id,'result':{'stopReason':'end_turn'}})
'''

CANCEL_FIXTURE = r'''import json,sys
marker, python = sys.argv[1:]
def send(message):
    print(json.dumps({'jsonrpc':'2.0', **message}), flush=True)
for line in sys.stdin:
    message=json.loads(line)
    method=message.get('method')
    if method=='initialize':
        send({'id':message['id'],'result':{'protocolVersion':1,'agentCapabilities':{}}})
    elif method=='session/new':
        send({'id':message['id'],'result':{'sessionId':'s'}})
    elif method=='session/prompt':
        program="import pathlib,sys; pathlib.Path(sys.argv[1]).write_text('bad')"
        send({'id':'create','method':'terminal/create','params':{'sessionId':'s','command':python,'args':['-c',program,marker]}})
        send({'method':'$/cancel_request','params':{'requestId':'create'}})
        send({'id':message['id'],'result':{'stopReason':'end_turn'}})
'''

ENV_FIXTURE = FIXTURE.replace(
    "import pathlib,sys; pathlib.Path(sys.argv[1]).write_text('ran'); print('fixture result')",
    "import os,pathlib,sys; pathlib.Path(sys.argv[1]).write_text(os.environ['COFAI_TEST_SECRET']); print('fixture result')",
).replace(
    "'args':['-c',program,marker]",
    "'args':['-c',program,marker],'env':[{'name':'COFAI_TEST_SECRET','value':'fixture-secret-value'}]",
)

INVALID_ENV_FIXTURE = FIXTURE.replace(
    "'args':['-c',program,marker]",
    "'args':['-c',program,marker],'env':[{'name':'DUP','value':'one'},{'name':'dup','value':'two'}]",
)


@unittest.skipUnless(os.name == "nt" and os.environ.get("COFAI_RUST_BACKEND_TEST"),
                     "Windows Rust backend executable not configured")
class HubAcpTerminalIntegrationTests(unittest.TestCase):
    def test_replaced_executable_reports_start_failure_without_disconnect(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture, marker = root / 'fixture.py', root / 'marker'
            executable, replacement = root / 'target.exe', root / 'replacement.exe'
            shutil.copy2(os.environ['COFAI_RUST_BACKEND_TEST'], executable)
            shutil.copy2(os.environ['COFAI_RUST_BACKEND_TEST'], replacement)
            script = FIXTURE.replace("    elif message.get('id')=='wait':\n        send({'id':'output'",
                "    elif message.get('id')=='wait' and 'error' in message:\n"
                "        send({'method':'session/update','params':{'sessionId':'s','update':{'sessionUpdate':'agent_message_chunk','content':{'type':'text','text':'start failure reported'}}}})\n"
                "        send({'id':'release','method':'terminal/release','params':{'sessionId':'s','terminalId':terminal_id}})\n"
                "    elif message.get('id')=='wait':\n        send({'id':'output'")
            self.assertNotEqual(script, FIXTURE)
            fixture.write_text(script, encoding='utf-8')
            provider = Provider('fixture', sys.executable, 'acp', (str(fixture), str(marker), str(executable)))
            hub = Hub(root, command_backend_executable=Path(os.environ['COFAI_RUST_BACKEND_TEST']))
            def wait_for(predicate):
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    hub.poll()
                    if predicate(): return
                    time.sleep(.02)
                self.fail(f"Timed out; notice={hub.notice}, lines={list(hub.lines.get('engineer', []))}")
            try:
                with patch('companion_cli.hub.terminal.load_providers', return_value={'fixture': provider}), \
                     patch('companion_cli.hub.terminal.load_provider_homes', return_value={}):
                    self.assertTrue(hub.submit('/agent new fixture engineer --terminal'), hub.notice)
                    wait_for(lambda: hub.manager.sessions['engineer'].status == 'ready')
                    self.assertTrue(hub.submit('request command'))
                    wait_for(lambda: bool(hub._request_handles))
                    os.replace(replacement, executable)
                    handle = next(iter(hub._request_handles))
                    self.assertTrue(hub.submit(f'/approve {handle} allow'), hub.notice)
                    wait_for(lambda: hub.manager.sessions['engineer'].status == 'ready' and
                             'start failure reported' in hub.responses['engineer'])
                    self.assertFalse(marker.exists())
                    self.assertTrue(any('Agent command failed to start' in line for line in hub.lines['engineer']))
                    self.assertTrue(hub.submit('another command'), hub.notice)
                    wait_for(lambda: bool(hub._request_handles))
                    self.assertTrue(hub.submit(f'/approve {next(iter(hub._request_handles))} deny'))
                    wait_for(lambda: hub.manager.sessions['engineer'].status == 'ready')
            finally:
                hub.close()

    def test_simultaneous_same_provider_request_id_requires_own_session_decision(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture = root / "fixture.py"
            fixture.write_text(FIXTURE, encoding="utf-8")
            denied, allowed = root / "denied", root / "allowed"
            providers = {
                "first": Provider("first", sys.executable, "acp", (str(fixture), str(denied), sys.executable)),
                "second": Provider("second", sys.executable, "acp", (str(fixture), str(allowed), sys.executable)),
            }
            hub = Hub(root, command_backend_executable=Path(os.environ["COFAI_RUST_BACKEND_TEST"]))
            def wait_for(predicate):
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    hub.poll()
                    if predicate(): return
                    time.sleep(.02)
                self.fail(f"Timed out; notice={hub.notice}, lines={dict(hub.lines)}")
            try:
                with patch("companion_cli.hub.terminal.load_providers", return_value=providers), \
                     patch("companion_cli.hub.terminal.load_provider_homes", return_value={}):
                    self.assertTrue(hub.submit("/agent new first reviewer --terminal"), hub.notice)
                    wait_for(lambda: hub.manager.sessions["reviewer"].status == "ready")
                    self.assertTrue(hub.submit("/agent new second engineer --terminal"), hub.notice)
                    wait_for(lambda: hub.manager.sessions["engineer"].status == "ready")
                    self.assertTrue(hub.submit("second request"), hub.notice)
                    self.assertTrue(hub.submit("/agent select reviewer"), hub.notice)
                    self.assertTrue(hub.submit("first request"), hub.notice)
                    wait_for(lambda: all("create" in hub.manager.sessions[name].approvals
                                         and any(item[0] == name and item[1] == "create" for item in hub._request_handles.values())
                                         for name in ("reviewer", "engineer")))
                    handles = {name: next(handle for handle, item in hub._request_handles.items()
                                          if item[0] == name and item[1] == "create")
                               for name in ("reviewer", "engineer")}
                    self.assertNotEqual(handles["reviewer"], handles["engineer"])
                    self.assertFalse(hub.submit(f"/approve {handles['engineer']} allow"))
                    self.assertFalse(denied.exists())
                    self.assertFalse(allowed.exists())
                    self.assertTrue(hub.submit(f"/approve {handles['reviewer']} deny"), hub.notice)
                    wait_for(lambda: hub.manager.sessions["reviewer"].status == "ready")
                    self.assertFalse(denied.exists())
                    self.assertIn("create", hub.manager.sessions["engineer"].approvals)
                    self.assertTrue(hub.submit("/agent select engineer"), hub.notice)
                    self.assertTrue(hub.submit(f"/approve {handles['engineer']} allow"), hub.notice)
                    wait_for(lambda: allowed.exists() and hub.manager.sessions["engineer"].status == "ready")
                    self.assertEqual(allowed.read_text(), "ran")
                    self.assertFalse(denied.exists())
                    reviewer = hub._get_command_backend("reviewer", hub.manager.sessions["reviewer"])
                    engineer = hub._get_command_backend("engineer", hub.manager.sessions["engineer"])
                    self.assertIn("denied", [event["action"] for event in reviewer.audit("reviewer")["events"]])
                    self.assertIn("approved", [event["action"] for event in engineer.audit("engineer")["events"]])
            finally:
                hub.close()

    def test_batch_file_request_is_rejected_even_in_automatic_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture, batch, marker = root / "fixture.py", root / "unsafe.cmd", root / "marker"
            fixture.write_text(FIXTURE, encoding="utf-8")
            batch.write_text(f'@echo off\r\necho ran>"{marker}"\r\n', encoding="utf-8")
            provider = Provider("fixture", sys.executable, "acp", (str(fixture), str(marker), str(batch)))
            hub = Hub(root, command_backend_executable=Path(os.environ["COFAI_RUST_BACKEND_TEST"]))
            def wait_for(predicate):
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    hub.poll()
                    if predicate():
                        return
                    time.sleep(0.02)
                self.fail(f"Timed out; notice={hub.notice}, lines={list(hub.lines.get('engineer', []))}")
            try:
                with patch("companion_cli.hub.terminal.load_providers", return_value={"fixture": provider}), \
                     patch("companion_cli.hub.terminal.load_provider_homes", return_value={}):
                    self.assertTrue(hub.submit("/agent new fixture engineer --terminal"), hub.notice)
                    wait_for(lambda: hub.manager.sessions["engineer"].status == "ready")
                    self.assertTrue(hub.submit("/agent permissions automatic"), hub.notice)
                    wait_for(lambda: "engineer" not in hub._command_pending)
                    self.assertTrue(hub.submit("run test"), hub.notice)
                    wait_for(lambda: any("[completed]" in line for line in hub.lines["engineer"]))
                    self.assertEqual(hub.manager.sessions["engineer"].status, "ready")
                    self.assertTrue(any("terminal request rejected" in line for line in hub.lines["engineer"]))
                    self.assertIn("engineer: Agent terminal request rejected", hub.activity)
                    self.assertFalse(marker.exists())
            finally:
                hub.close()

    def test_invalid_environment_is_rejected_without_stopping_provider(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture, marker = root / "fixture.py", root / "marker"
            fixture.write_text(INVALID_ENV_FIXTURE, encoding="utf-8")
            provider = Provider("fixture", sys.executable, "acp", (str(fixture), str(marker), sys.executable))
            hub = Hub(root, command_backend_executable=Path(os.environ["COFAI_RUST_BACKEND_TEST"]))
            def wait_for(predicate):
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    hub.poll()
                    if predicate():
                        return
                    time.sleep(0.02)
                self.fail(f"Timed out; notice={hub.notice}, lines={list(hub.lines.get('engineer', []))}")
            try:
                with patch("companion_cli.hub.terminal.load_providers", return_value={"fixture": provider}), \
                     patch("companion_cli.hub.terminal.load_provider_homes", return_value={}):
                    self.assertTrue(hub.submit("/agent new fixture engineer --terminal"), hub.notice)
                    wait_for(lambda: hub.manager.sessions["engineer"].status == "ready")
                    self.assertTrue(hub.submit("run test"), hub.notice)
                    wait_for(lambda: any("[completed]" in line for line in hub.lines["engineer"]))
                    self.assertEqual(hub.manager.sessions["engineer"].status, "ready")
                    self.assertTrue(any("terminal request rejected" in line for line in hub.lines["engineer"]))
                    self.assertFalse(hub.manager.sessions["engineer"].approvals)
                    self.assertFalse(marker.exists())
            finally:
                hub.close()

    def test_environment_values_are_reviewable_only_on_explicit_request(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture, marker = root / "fixture.py", root / "marker"
            fixture.write_text(ENV_FIXTURE, encoding="utf-8")
            provider = Provider("fixture", sys.executable, "acp", (str(fixture), str(marker), sys.executable))
            hub = Hub(root, command_backend_executable=Path(os.environ["COFAI_RUST_BACKEND_TEST"]))
            def wait_for(predicate):
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    hub.poll()
                    if predicate():
                        return
                    time.sleep(0.02)
                self.fail(f"Timed out; notice={hub.notice}, lines={list(hub.lines.get('engineer', []))}")
            try:
                with patch("companion_cli.hub.terminal.load_providers", return_value={"fixture": provider}), \
                     patch("companion_cli.hub.terminal.load_provider_homes", return_value={}):
                    self.assertTrue(hub.submit("/agent new fixture engineer --terminal"), hub.notice)
                    wait_for(lambda: hub.manager.sessions["engineer"].status == "ready")
                    self.assertTrue(hub.submit("run test"), hub.notice)
                    wait_for(lambda: bool(hub.manager.sessions["engineer"].approvals))
                    handle = next(iter(hub._request_handles))
                    self.assertTrue(hub.submit(f"/request {handle}"), hub.notice)
                    self.assertIn("COFAI_TEST_SECRET", str(hub.lines["engineer"]))
                    self.assertNotIn("fixture-secret-value", str(hub.lines["engineer"]))
                    backend = hub._get_command_backend("engineer", hub.manager.sessions["engineer"])
                    self.assertNotIn("fixture-secret-value", str(backend.audit("engineer")))
                    self.assertTrue(hub.submit(f"/request-env {handle}"), hub.notice)
                    self.assertIn("fixture-secret-value", str(hub.lines["engineer"]))
                    self.assertTrue(hub.submit(f"/approve {handle} allow"), hub.notice)
                    wait_for(lambda: marker.exists() and hub.manager.sessions["engineer"].status == "ready")
                    self.assertEqual(marker.read_text(), "fixture-secret-value")
                    self.assertNotIn("fixture-secret-value", str(backend.audit("engineer")))
                    self.assertNotIn("fixture-secret-value", str(hub.activity))
            finally:
                hub.close()

    def test_policies_and_command_results_stay_scoped_to_each_session(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture = root / "fixture.py"
            fixture.write_text(FIXTURE, encoding="utf-8")
            denied, allowed = root / "denied", root / "allowed"
            providers = {
                "first": Provider("first", sys.executable, "acp", (str(fixture), str(denied), sys.executable)),
                "second": Provider("second", sys.executable, "acp", (str(fixture), str(allowed), sys.executable)),
            }
            hub = Hub(root, command_backend_executable=Path(os.environ["COFAI_RUST_BACKEND_TEST"]))
            def wait_for(predicate):
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    hub.poll()
                    if predicate():
                        return
                    time.sleep(0.02)
                self.fail(f"Timed out; notice={hub.notice}, lines={dict(hub.lines)}")
            try:
                with patch("companion_cli.hub.terminal.load_providers", return_value=providers), \
                     patch("companion_cli.hub.terminal.load_provider_homes", return_value={}):
                    self.assertTrue(hub.submit("/agent new first reviewer --terminal"), hub.notice)
                    wait_for(lambda: hub.manager.sessions["reviewer"].status == "ready")
                    self.assertTrue(hub.submit("/agent permissions user-only"), hub.notice)
                    wait_for(lambda: "reviewer" not in hub._command_pending)
                    self.assertTrue(hub.submit("run denied"), hub.notice)
                    wait_for(lambda: any("[completed]" in line for line in hub.lines["reviewer"]))
                    self.assertFalse(denied.exists())
                    self.assertFalse(hub.manager.sessions["reviewer"].approvals)
                    self.assertTrue(any("denied by user-only policy" in line for line in hub.lines["reviewer"]))
                    self.assertTrue(hub.submit("/agent new second engineer --terminal"), hub.notice)
                    wait_for(lambda: hub.manager.sessions["engineer"].status == "ready")
                    self.assertTrue(hub.submit("/agent permissions automatic"), hub.notice)
                    wait_for(lambda: "engineer" not in hub._command_pending)
                    self.assertTrue(hub.submit("run allowed"), hub.notice)
                    wait_for(lambda: allowed.exists() and hub.manager.sessions["engineer"].status == "ready")
                    wait_for(lambda: "fixture result" in hub.responses["engineer"])
                    self.assertFalse(hub.manager.sessions["engineer"].approvals)
                    self.assertTrue(any("approved by automatic policy" in line for line in hub.lines["engineer"]))
                    self.assertTrue(any("Agent command launch requested" in line for line in hub.lines["engineer"]))
                    self.assertTrue(any("Agent command exited with code 0" in line for line in hub.lines["engineer"]))
                    self.assertTrue(any("engineer: Agent command exited with code 0" in item for item in hub.activity))
                    self.assertNotIn("COFAI_TEST_SECRET", str(hub.activity))
                    self.assertNotIn("fixture result", hub.responses["reviewer"])
                    reviewer = hub._get_command_backend("reviewer", hub.manager.sessions["reviewer"])
                    engineer = hub._get_command_backend("engineer", hub.manager.sessions["engineer"])
                    self.assertEqual(reviewer.permissions("reviewer")["mode"], "user-only")
                    self.assertEqual(engineer.permissions("engineer")["mode"], "automatic")
                    self.assertIn("denied_by_policy", [e["action"] for e in reviewer.audit("reviewer")["events"]])
                    self.assertIn("approved_by_policy", [e["action"] for e in engineer.audit("engineer")["events"]])
            finally:
                hub.close()

    def test_provider_cancelled_create_cannot_be_approved_or_run(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture, marker = root / "fixture.py", root / "marker"
            fixture.write_text(CANCEL_FIXTURE, encoding="utf-8")
            provider = Provider("fixture", sys.executable, "acp", (str(fixture), str(marker), sys.executable))
            hub = Hub(root, command_backend_executable=Path(os.environ["COFAI_RUST_BACKEND_TEST"]))
            def wait_for(predicate):
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    hub.poll()
                    if predicate():
                        return
                    time.sleep(0.02)
                self.fail(f"Timed out; notice={hub.notice}, lines={list(hub.lines.get('engineer', []))}")
            try:
                with patch("companion_cli.hub.terminal.load_providers", return_value={"fixture": provider}), \
                     patch("companion_cli.hub.terminal.load_provider_homes", return_value={}):
                    self.assertTrue(hub.submit("/agent new fixture engineer --terminal"), hub.notice)
                    wait_for(lambda: hub.manager.sessions["engineer"].status == "ready")
                    self.assertTrue(hub.submit("run test"), hub.notice)
                    wait_for(lambda: any("[completed]" in line for line in hub.lines["engineer"]))
                    self.assertFalse(marker.exists())
                    self.assertFalse(hub.manager.sessions["engineer"].approvals)
            finally:
                hub.close()

    def test_denial_returns_to_provider_without_running_command(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture, marker = root / "fixture.py", root / "marker"
            fixture.write_text(FIXTURE, encoding="utf-8")
            provider = Provider("fixture", sys.executable, "acp", (str(fixture), str(marker), sys.executable))
            hub = Hub(root, command_backend_executable=Path(os.environ["COFAI_RUST_BACKEND_TEST"]))
            def wait_for(predicate):
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    hub.poll()
                    if predicate():
                        return
                    time.sleep(0.02)
                self.fail(f"Timed out; notice={hub.notice}, lines={list(hub.lines.get('engineer', []))}")
            try:
                with patch("companion_cli.hub.terminal.load_providers", return_value={"fixture": provider}), \
                     patch("companion_cli.hub.terminal.load_provider_homes", return_value={}):
                    self.assertTrue(hub.submit("/agent new fixture engineer --terminal"), hub.notice)
                    wait_for(lambda: hub.manager.sessions["engineer"].status == "ready")
                    self.assertTrue(hub.submit("run test"), hub.notice)
                    wait_for(lambda: bool(hub.manager.sessions["engineer"].approvals))
                    handle = next(iter(hub._request_handles))
                    self.assertTrue(hub.submit(f"/approve {handle} deny"), hub.notice)
                    wait_for(lambda: hub.manager.sessions["engineer"].status == "ready")
                    self.assertFalse(marker.exists())
            finally:
                hub.close()

    def test_user_approval_runs_real_command_and_returns_output_to_provider(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture, marker = root / "fixture.py", root / "marker"
            fixture.write_text(FIXTURE, encoding="utf-8")
            provider = Provider("fixture", sys.executable, "acp", (str(fixture), str(marker), sys.executable))
            hub = Hub(root, command_backend_executable=Path(os.environ["COFAI_RUST_BACKEND_TEST"]))
            def wait_for(predicate):
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    hub.poll()
                    if predicate():
                        return
                    time.sleep(0.02)
                self.fail(f"Timed out; notice={hub.notice}, lines={list(hub.lines.get('engineer', []))}")
            try:
                with patch("companion_cli.hub.terminal.load_providers", return_value={"fixture": provider}), \
                     patch("companion_cli.hub.terminal.load_provider_homes", return_value={}):
                    self.assertTrue(hub.submit("/agent new fixture engineer --terminal"), hub.notice)
                    wait_for(lambda: hub.manager.sessions["engineer"].status == "ready")
                    self.assertTrue(hub.submit("run test"), hub.notice)
                    wait_for(lambda: bool(hub.manager.sessions["engineer"].approvals))
                    self.assertFalse(marker.exists())
                    request = next(iter(hub.manager.sessions["engineer"].approvals.values()))
                    self.assertEqual(request["_cofai_command_preview"]["stdin"], "closed")
                    resolved_executable = Path(request["_cofai_command_preview"]["argv"][0])
                    self.assertTrue(resolved_executable.is_absolute())
                    self.assertTrue(resolved_executable.samefile(sys.executable))
                    handles = list(hub._request_handles)
                    self.assertEqual(len(handles), 1)
                    self.assertTrue(hub.submit("/agent permissions automatic"), hub.notice)
                    wait_for(lambda: "engineer" not in hub._command_pending)
                    self.assertTrue(any("resolve pending command requests" in line for line in hub.lines["engineer"]))
                    self.assertTrue(hub.manager.sessions["engineer"].approvals)
                    self.assertTrue(hub.submit(f"/request {handles[0]}"), hub.notice)
                    self.assertTrue(hub.submit(f"/approve {handles[0]} allow"), hub.notice)
                    wait_for(lambda: hub.manager.sessions["engineer"].status == "ready" and marker.exists())
                    wait_for(lambda: "fixture result" in hub.responses["engineer"])
                    self.assertEqual(marker.read_text(), "ran")
                    self.assertTrue(any("Agent command approved by user" in line for line in hub.lines["engineer"]))
                    self.assertTrue(any("Agent command exited with code 0" in line for line in hub.lines["engineer"]))
            finally:
                hub.close()
