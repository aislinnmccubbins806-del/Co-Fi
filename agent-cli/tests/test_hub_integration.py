"""Exercise the actual process transport, adapter, manager and inbox together."""
import json
import os
import queue
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from companion_cli.hub.kiro import KiroSession
from companion_cli.hub.codex import CodexSession
from companion_cli.hub.claude import ClaudeSession
from companion_cli.hub.claude_transport import ClaudeStreamProcess
from companion_cli.hub.claude_permissions import ClaudePermissionGate
from companion_cli.hub.terminal import Hub
from companion_cli.hub.transport import JsonRpcProcess


AGENT = r'''
import json, sys
for line in sys.stdin:
    m = json.loads(line)
    method = m.get("method")
    params = m.get("params", {})
    if method == "initialize": result = {"protocolVersion": 1, "agentCapabilities": {}}
    elif method == "session/new": result = {"sessionId": "test-session", "configOptions": [{"id":"model", "category":"model", "type":"select", "currentValue":"m1", "options":[{"value":"m1", "name":"First"}, {"value":"m2", "name":"Second"}]}]}
    elif method == "session/set_config_option":
        result = {"configOptions": [{"id":"model", "category":"model", "type":"select", "currentValue":params["value"], "options":[{"value":"m1", "name":"First"}, {"value":"m2", "name":"Second"}]}]}
    elif method == "session/prompt":
        print(json.dumps({"jsonrpc":"2.0","id":"unsupported-1","method":"fs/write_text_file","params":{}}), flush=True)
        print(json.dumps({"jsonrpc":"2.0","method":"session/update","params":{"sessionId":"different-session","update":{"sessionUpdate":"agent_message_chunk","content":{"type":"text","text":"foreign-kiro"}}}}), flush=True)
        print(json.dumps({"jsonrpc":"2.0","method":"session/update","params":{"sessionId":"test-session","update":{"sessionUpdate":"agent_message_chunk","content":{"type":"text","text":"Hello from fixture"}}}}), flush=True)
        result = {"stopReason":"end_turn"}
    else: continue
    print(json.dumps({"jsonrpc":"2.0","id":m["id"],"result":result}), flush=True)
'''

CODEX_AGENT = r'''
import json, sys
def send(message): print(json.dumps(message), flush=True)
for line in sys.stdin:
    m = json.loads(line)
    method = m.get("method")
    if method == "initialize": send({"id":m["id"],"result":{}})
    elif method == "thread/start": send({"id":m["id"],"result":{"thread":{"id":"codex-fixture"}}})
    elif method == "turn/start":
        send({"id":m["id"],"result":{"turn":{"id":"turn-1"}}})
        send({"method":"turn/started","params":{"threadId":"codex-fixture","turn":{"id":"turn-1"}}})
        send({"id":"approval-1","method":"item/commandExecution/requestApproval","params":{"threadId":"codex-fixture","availableDecisions":["accept","decline"]}})
    elif m.get("id") == "approval-1":
        text = "Approved" if m.get("result",{}).get("decision") == "accept" else "Declined"
        send({"method":"item/agentMessage/delta","params":{"threadId":"different-thread","delta":"foreign-codex"}})
        send({"method":"item/agentMessage/delta","params":{"threadId":"codex-fixture","delta":text}})
        send({"method":"turn/completed","params":{"threadId":"codex-fixture","turn":{"id":"turn-1","status":"completed"}}})
'''

EARLY_CODEX_AGENT = r'''
import json, sys
def send(value): print(json.dumps(value),flush=True)
for line in sys.stdin:
    message=json.loads(line)
    method=message.get("method")
    if method=="initialize": send({"id":message["id"],"result":{}})
    elif method=="thread/start": send({"id":message["id"],"result":{"thread":{"id":"codex-fixture"}}})
    elif method=="turn/start":
        send({"method":"item/agentMessage/delta","params":{"threadId":"codex-fixture","delta":"Fast answer"}})
        send({"method":"turn/completed","params":{"threadId":"codex-fixture","turn":{"id":"fast-turn","status":"completed"}}})
        send({"id":message["id"],"result":{"turn":{"id":"fast-turn"}}})
'''

RESUME_AGENT = r'''
import json, sys
for line in sys.stdin:
    message = json.loads(line)
    method = message.get("method")
    with open(sys.argv[1], "a", encoding="utf-8") as log:
        log.write(str(method) + "\n")
    if method == "initialize":
        result = {"protocolVersion": 1, "agentCapabilities": {"loadSession": True}}
    elif method == "session/load":
        assert message["params"]["sessionId"] == "saved-id"
        print(json.dumps({"jsonrpc":"2.0","method":"session/update","params":{"sessionId":"saved-id","update":{"sessionUpdate":"agent_message_chunk","content":{"type":"text","text":"Earlier response"}}}}), flush=True)
        result = {}
    else:
        result = {"stopReason": "end_turn"}
    print(json.dumps({"jsonrpc":"2.0","id":message["id"],"result":result}), flush=True)
'''

RESUME_CODEX_AGENT = r'''
import json, sys
for line in sys.stdin:
    message = json.loads(line)
    method = message.get("method")
    with open(sys.argv[1], "a", encoding="utf-8") as log:
        log.write(str(method) + "\n")
    if method == "initialized":
        continue
    if method == "initialize":
        result = {}
    elif method == "thread/resume":
        assert message["params"]["threadId"] == "saved-thread"
        result = {"thread": {"id": "saved-thread", "turns": [{"items": [{"type": "agentMessage", "text": "Earlier Codex response"}]}]}}
    else:
        result = {"turn": {"id": "unexpected"}}
    print(json.dumps({"id":message["id"],"result":result}), flush=True)
'''

RESUME_CODEX_APPROVAL_AGENT = r'''
import json, sys
resume_id = None
for line in sys.stdin:
    message = json.loads(line)
    method = message.get("method")
    if method == "initialized":
        continue
    if method == "initialize":
        print(json.dumps({"id":message["id"],"result":{}}),flush=True)
    elif method == "thread/resume":
        resume_id = message["id"]
        print(json.dumps({"id":"approval-early","method":"item/commandExecution/requestApproval","params":{"threadId":"saved-thread"}}),flush=True)
    elif message.get("id") == "approval-early":
        with open(sys.argv[1],"w",encoding="utf-8") as log:
            json.dump(message.get("result"),log)
        print(json.dumps({"id":resume_id,"result":{"thread":{"id":"saved-thread","turns":[]}}}),flush=True)
'''

CLAUDE_AGENT = r'''
import json, sys
session=sys.argv[1]
user_id=None
def send(value): print(json.dumps(value),flush=True)
for line in sys.stdin:
    message=json.loads(line)
    if message.get("type")=="control_request" and message["request"]["subtype"]=="initialize":
        send({"type":"control_response","response":{"subtype":"success","request_id":message["request_id"],"response":{"session_state":"idle","current_permission_mode":"default","models":[{"value":"fixture-model","displayName":"Fixture model"}]},"pending_permission_requests":[],"pending_user_dialog_requests":[]}})
    elif message.get("type")=="control_request" and message["request"]["subtype"]=="set_model":
        if len(sys.argv)>2:
            with open(sys.argv[2],"w",encoding="utf-8") as log:
                json.dump(message["request"],log)
        send({"type":"control_response","response":{"subtype":"success","request_id":message["request_id"]}})
    elif message.get("type")=="user":
        user_id=message["uuid"]
        send({"type":"system","subtype":"init","session_id":session})
        send({"type":"stream_event","session_id":session,"parent_tool_use_id":None,"event":{"type":"message_start","message":{"id":"msg-1"}}})
        send({"type":"stream_event","session_id":session,"parent_tool_use_id":None,"event":{"type":"content_block_delta","delta":{"type":"text_delta","text":"Hello "}}})
        send({"type":"assistant","session_id":session,"parent_tool_use_id":None,"message":{"id":"msg-1","content":[{"type":"text","text":"Hello "}]}})
        send({"type":"control_request","request_id":"p1","request":{"subtype":"can_use_tool","tool_name":"Read","tool_use_id":"tool-1","input":{"path":"file.txt"}}})
    elif message.get("type")=="control_response":
        decision=message["response"]["response"]["behavior"]
        send({"type":"assistant","session_id":session,"parent_tool_use_id":None,"message":{"id":"msg-2","content":[{"type":"text","text":decision}]}})
        send({"type":"result","subtype":"success","is_error":False,"session_id":session,"user_message_uuid":user_id,"result":"Hello "+decision})
'''

RESUME_CLAUDE_AGENT = r'''
import json, sys
session, logpath = sys.argv[1:3]
for line in sys.stdin:
    message=json.loads(line)
    with open(logpath,"a",encoding="utf-8") as log:
        log.write(message.get("type", "unknown")+"\n")
    if message.get("type")=="control_request" and message["request"]["subtype"]=="initialize":
        print(json.dumps({"type":"control_response","response":{"subtype":"success","request_id":message["request_id"],"response":{"session_state":"idle","current_permission_mode":"default"},"pending_permission_requests":[],"pending_user_dialog_requests":[]}}),flush=True)
    elif message.get("type")=="control_request" and message["request"]["subtype"]=="export_conversation":
        print(json.dumps({"type":"control_response","response":{"subtype":"success","request_id":message["request_id"],"response":{"text":"Earlier user and assistant text","default_filename":"ignored.txt"}}}),flush=True)
    elif message.get("type")=="user":
        print(json.dumps({"type":"system","subtype":"init","session_id":session}),flush=True)
        print(json.dumps({"type":"result","subtype":"success","is_error":False,"session_id":session,"user_message_uuid":message["uuid"],"result":"Restored final response"}),flush=True)
'''


class HubIntegrationTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("COFAI_RUST_PROVIDER_TEST"), "Rust provider service not configured")
    def test_cli_switch_starts_independent_python_and_rust_sessions(self):
        from companion_cli.hub.providers import Provider
        from companion_cli.hub.rust_provider_transport import RustProviderTransport
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture = root / "fixture.py"
            fixture.write_text(AGENT, encoding="utf-8")
            provider = Provider("fixture", sys.executable, "acp", ("-u", str(fixture)))
            hub = Hub(root)
            def wait_for(predicate):
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    hub.poll()
                    if predicate(): return
                    time.sleep(.01)
                self.fail(f"Timed out; notice={hub.notice}, lines={dict(hub.lines)}")
            try:
                with patch("companion_cli.hub.terminal.load_providers", return_value={"fixture": provider}), \
                     patch("companion_cli.hub.terminal.load_provider_homes", return_value={}):
                    self.assertTrue(hub.submit("/transport python"), hub.notice)
                    self.assertTrue(hub.submit("/agent new fixture one"), hub.notice)
                    wait_for(lambda: hub.manager.sessions["one"].status == "ready")
                    first = hub.manager.sessions["one"].adapter.transport
                    self.assertIsInstance(first, JsonRpcProcess)
                    self.assertTrue(hub.submit(f'/transport rust "{os.environ["COFAI_RUST_PROVIDER_TEST"]}"'), hub.notice)
                    self.assertTrue(hub.submit("/agent new fixture two"), hub.notice)
                    wait_for(lambda: hub.manager.sessions["two"].status == "ready")
                    self.assertIsInstance(hub.manager.sessions["two"].adapter.transport, RustProviderTransport)
                    self.assertIs(hub.manager.sessions["one"].adapter.transport, first)
                    self.assertTrue(hub.submit("second task"), hub.notice)
                    self.assertTrue(hub.submit("/agent select one"), hub.notice)
                    self.assertTrue(hub.submit("first task"), hub.notice)
                    wait_for(lambda: bool(hub.responses["one"]) and bool(hub.responses["two"]))
                    self.assertEqual(hub.responses["one"], "Hello from fixture")
                    self.assertEqual(hub.responses["two"], "Hello from fixture")
            finally:
                hub.close()

    @unittest.skipUnless(os.environ.get("COFAI_RUST_PROVIDER_TEST"), "Rust provider service not configured")
    def test_rust_claude_resume_and_permission_through_hub(self):
        from companion_cli.hub.rust_claude_transport import RustClaudeStreamProcess
        service = Path(os.environ["COFAI_RUST_PROVIDER_TEST"])
        with patch(__name__ + ".ClaudeStreamProcess", side_effect=lambda argv, cwd: RustClaudeStreamProcess(service, argv, cwd)):
            self.test_claude_resume_does_not_send_a_prompt_without_user_action()
            self.test_claude_stream_and_permission_through_manager_and_hub()
            self.test_claude_model_commands_target_only_selected_process()

    @unittest.skipUnless(os.environ.get("COFAI_RUST_PROVIDER_TEST"), "Rust provider service not configured")
    def test_rust_claude_sessions_keep_same_permission_id_isolated(self):
        from collections import deque
        from companion_cli.hub.rust_claude_transport import RustClaudeStreamProcess
        service = Path(os.environ["COFAI_RUST_PROVIDER_TEST"])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hub = Hub(root)
            for name in ("first", "second"):
                adapter = ClaudeSession(sys.executable, root)
                fixture = CLAUDE_AGENT.replace("Hello ", name + " ")
                adapter.transport = RustClaudeStreamProcess(service, [sys.executable, "-u", "-c", fixture, adapter.session_id], root)
                adapter.permissions = ClaudePermissionGate(adapter.transport)
                hub.lines[name] = deque(maxlen=2000)
                hub.responses[name] = ""
                hub.current_response[name] = ""
                hub.scroll[name] = 0
                hub.manager.add(name, lambda adapter=adapter: adapter, provider="claude")
            try:
                deadline = time.monotonic() + 10
                while any(s.status != "ready" for s in hub.manager.sessions.values()) and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(.01)
                self.assertTrue(all(s.status == "ready" for s in hub.manager.sessions.values()))
                hub.select_session(0)
                self.assertTrue(hub.submit("first task"))
                hub.select_session(1)
                self.assertTrue(hub.submit("second task"))
                while any("p1" not in s.approvals for s in hub.manager.sessions.values()) and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(.01)
                self.assertTrue(all("p1" in s.approvals for s in hub.manager.sessions.values()))
                hub.manager.respond_permission("first", "p1", "deny")
                while not hub.responses["first"] and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(.01)
                self.assertEqual(hub.responses["first"], "first deny")
                self.assertEqual(hub.responses["second"], "")
                self.assertIn("p1", hub.manager.sessions["second"].approvals)
                hub.manager.respond_permission("second", "p1", "allow")
                while not hub.responses["second"] and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(.01)
                self.assertEqual(hub.responses["second"], "second allow")
                self.assertEqual(hub.responses["first"], "first deny")
            finally:
                hub.close()

    def test_codex_early_completion_preserves_stream_before_completion(self):
        from collections import deque
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hub = Hub(root)
            adapter = CodexSession(sys.executable, root)
            adapter.transport = JsonRpcProcess([sys.executable, "-u", "-c", EARLY_CODEX_AGENT], root, jsonrpc=False)
            hub.lines["codex"] = deque(maxlen=2000)
            hub.responses["codex"] = ""
            hub.current_response["codex"] = ""
            hub.scroll["codex"] = 0
            session = hub.manager.add("codex", lambda: adapter, provider="codex")
            try:
                deadline = time.monotonic() + 8
                while session.status != "ready" and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(.01)
                hub.poll()
                self.assertTrue(hub.submit("fast task"))
                while not hub.responses["codex"] and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(.01)
                self.assertEqual(hub.responses["codex"], "Fast answer")
                self.assertEqual(session.status, "ready")
            finally:
                hub.close()

    def test_claude_resume_does_not_send_a_prompt_without_user_action(self):
        import uuid
        from companion_cli.hub.providers import Provider
        from companion_cli.hub.session_store import SessionStore
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hub = Hub(root)
            hub.store = SessionStore(root, data_dir=root / "metadata")
            session_id = str(uuid.uuid4())
            hub.store.save("reviewer", "claude", session_id)
            logpath = root / "provider-events.txt"
            def create_adapter(executable, workspace, **kwargs):
                adapter = ClaudeSession(executable, workspace, **kwargs)
                adapter.transport = ClaudeStreamProcess([sys.executable, "-u", "-c", RESUME_CLAUDE_AGENT, session_id, str(logpath)], root)
                adapter.permissions = ClaudePermissionGate(adapter.transport)
                return adapter
            provider = Provider("claude", sys.executable, "claude")
            try:
                with patch("companion_cli.hub.terminal.load_providers", return_value={"claude": provider}), patch("companion_cli.hub.terminal.ClaudeSession", side_effect=create_adapter):
                    self.assertTrue(hub.submit("/resume reviewer --trust-workspace"))
                session = hub.manager.sessions["reviewer"]
                deadline = time.monotonic() + 8
                while session.status == "starting" and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(.01)
                self.assertEqual(session.status, "ready")
                hub.poll()
                self.assertEqual(logpath.read_text(encoding="utf-8").splitlines(), ["control_request", "control_request"])
                self.assertTrue(any("Earlier user and assistant text" in line for line in hub.lines["reviewer"]))
                self.assertTrue(any("tool summaries do not verify execution" in line for line in hub.lines["reviewer"]))
                self.assertEqual(hub.responses["reviewer"], "")
                self.assertFalse(session.adapter.session_confirmed)
                self.assertTrue(hub.submit("continue"))
                while session.status == "running" and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(.01)
                self.assertEqual(session.status, "ready")
                hub.poll()
                self.assertTrue(session.adapter.session_confirmed)
                self.assertEqual(hub.responses["reviewer"], "Restored final response")
                self.assertEqual(logpath.read_text(encoding="utf-8").splitlines(), ["control_request", "control_request", "user"])
            finally:
                hub.close()

    def test_claude_model_commands_target_only_selected_process(self):
        from collections import deque
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hub = Hub(root)
            for name in ("first", "second"):
                adapter = ClaudeSession(sys.executable, root)
                adapter.transport = ClaudeStreamProcess([sys.executable, "-u", "-c", CLAUDE_AGENT, adapter.session_id, str(root / (name + ".json"))], root)
                adapter.permissions = ClaudePermissionGate(adapter.transport)
                hub.lines[name] = deque(maxlen=2000)
                hub.responses[name] = ""
                hub.current_response[name] = ""
                hub.scroll[name] = 0
                hub.manager.add(name, lambda adapter=adapter: adapter, provider="claude")
            try:
                deadline = time.monotonic() + 8
                while any(session.status != "ready" for session in hub.manager.sessions.values()) and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(.01)
                hub.poll()
                hub.selected = 1
                self.assertTrue(hub.submit("/models"))
                while not any("fixture-model" in line for line in hub.lines["second"]) and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(.01)
                self.assertTrue(any("fixture-model" in line for line in hub.lines["second"]))
                self.assertTrue(hub.submit("/model fixture-model"))
                while not any("Provider accepted model request" in line for line in hub.lines["second"]) and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(.01)
                self.assertTrue(any("Provider accepted model request" in line for line in hub.lines["second"]))
                self.assertEqual(json.loads((root / "second.json").read_text(encoding="utf-8")), {"subtype": "set_model", "model": "fixture-model"})
                self.assertFalse((root / "first.json").exists())
            finally:
                hub.close()

    def test_claude_stream_and_permission_through_manager_and_hub(self):
        from collections import deque
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hub = Hub(root)
            adapter = ClaudeSession(sys.executable, root)
            adapter.transport = ClaudeStreamProcess([sys.executable, "-u", "-c", CLAUDE_AGENT, adapter.session_id], root)
            adapter.permissions = ClaudePermissionGate(adapter.transport)
            hub.lines["claude"] = deque(maxlen=2000)
            hub.responses["claude"] = ""
            hub.current_response["claude"] = ""
            hub.scroll["claude"] = 0
            hub.manager.add("claude", lambda: adapter, provider="claude")
            try:
                deadline = time.monotonic() + 8
                while hub.manager.sessions["claude"].status != "ready" and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(0.01)
                self.assertTrue(hub.submit("do work"))
                while "p1" not in hub.manager.sessions["claude"].approvals and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(0.01)
                self.assertIn("p1", hub.manager.sessions["claude"].approvals)
                hub.poll()
                self.assertEqual(hub.current_response["claude"], "Hello ")
                self.assertTrue(any("(@1)" in line for line in hub.lines["claude"]))
                self.assertTrue(hub.submit("/approve @1 deny"))
                while not hub.responses["claude"] and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(0.01)
                self.assertEqual(hub.responses["claude"], "Hello deny")
                self.assertFalse(any(line == "[completed] Hello deny" for line in hub.lines["claude"]))
            finally:
                hub.close()

    def test_codex_resume_can_present_an_approval_before_ready(self):
        from companion_cli.hub.providers import Provider
        from companion_cli.hub.session_store import SessionStore
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            choice = root / "choice.json"
            hub = Hub(root)
            hub.store = SessionStore(root, data_dir=root / "metadata")
            hub.store.save("reviewer", "codex", "saved-thread")
            def create_adapter(executable, workspace, **kwargs):
                adapter = CodexSession(executable, workspace, **kwargs)
                adapter.transport = JsonRpcProcess([sys.executable, "-u", "-c", RESUME_CODEX_APPROVAL_AGENT, str(choice)], root, jsonrpc=False)
                return adapter
            provider = Provider("codex", sys.executable, "codex")
            try:
                with patch("companion_cli.hub.terminal.load_providers", return_value={"codex": provider}), patch("companion_cli.hub.terminal.CodexSession", side_effect=create_adapter):
                    self.assertTrue(hub.submit("/resume reviewer"))
                    session = hub.manager.sessions["reviewer"]
                    deadline = time.monotonic() + 5
                    while "approval-early" not in session.approvals and time.monotonic() < deadline:
                        hub.poll()
                        time.sleep(0.01)
                    self.assertIn("approval-early", session.approvals)
                    self.assertEqual(session.status, "starting")
                    self.assertFalse(choice.exists())
                    self.assertTrue(hub.submit("/approve approval-early decline"))
                    while session.status != "ready" and time.monotonic() < deadline:
                        hub.poll()
                        time.sleep(0.01)
                    self.assertEqual(session.status, "ready")
                    self.assertEqual(json.loads(choice.read_text(encoding="utf-8")), {"decision": "decline"})
            finally:
                hub.close()

    def test_saved_codex_session_resumes_without_sending_a_prompt(self):
        from companion_cli.hub.providers import Provider
        from companion_cli.hub.session_store import SessionStore
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            log = root / "methods.txt"
            hub = Hub(root)
            hub.store = SessionStore(root, data_dir=root / "metadata")
            hub.store.save("reviewer", "codex", "saved-thread")

            def create_adapter(executable, workspace, **kwargs):
                adapter = CodexSession(executable, workspace, **kwargs)
                adapter.transport = JsonRpcProcess([sys.executable, "-u", "-c", RESUME_CODEX_AGENT, str(log)], root, jsonrpc=False)
                return adapter

            provider = Provider("codex", sys.executable, "codex")
            try:
                with patch("companion_cli.hub.terminal.load_providers", return_value={"codex": provider}), patch("companion_cli.hub.terminal.CodexSession", side_effect=create_adapter):
                    self.assertTrue(hub.submit("/resume reviewer"))
                    deadline = time.monotonic() + 5
                    while hub.manager.sessions["reviewer"].status != "ready" and time.monotonic() < deadline:
                        hub.poll()
                        time.sleep(0.01)
                    self.assertEqual(hub.manager.sessions["reviewer"].status, "ready")
                    hub.poll()
                    self.assertIn("[History] Agent: Earlier Codex response", hub.lines["reviewer"])
                    self.assertEqual(hub.responses["reviewer"], "")
            finally:
                hub.close()
            self.assertEqual(log.read_text(encoding="utf-8").splitlines(), ["initialize", "initialized", "thread/resume"])

    def test_saved_acp_session_resumes_without_sending_a_prompt(self):
        from companion_cli.hub.providers import Provider
        from companion_cli.hub.session_store import SessionStore
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            log = root / "methods.txt"
            hub = Hub(root)
            hub.store = SessionStore(root, data_dir=root / "metadata")
            hub.store.save("reviewer", "custom", "saved-id")

            def create_adapter(executable, workspace, **kwargs):
                adapter = KiroSession(executable, workspace, **kwargs)
                adapter.transport = JsonRpcProcess([sys.executable, "-u", "-c", RESUME_AGENT, str(log)], root)
                return adapter

            provider = Provider("custom", sys.executable, "acp")
            try:
                with patch("companion_cli.hub.terminal.load_providers", return_value={"custom": provider}), patch("companion_cli.hub.terminal.KiroSession", side_effect=create_adapter):
                    self.assertTrue(hub.submit("/resume reviewer"))
                    deadline = time.monotonic() + 5
                    while hub.manager.sessions["reviewer"].status != "ready" and time.monotonic() < deadline:
                        hub.poll()
                        time.sleep(0.01)
                    self.assertEqual(hub.manager.sessions["reviewer"].status, "ready")
                    hub.poll()
                    self.assertIn("[History] Agent: Earlier response", hub.lines["reviewer"])
                    self.assertEqual(hub.responses["reviewer"], "")
            finally:
                hub.close()
            self.assertEqual(log.read_text(encoding="utf-8").splitlines(), ["initialize", "session/load"])

    def test_two_real_stdio_sessions_and_explicit_approval(self):
        from collections import deque
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hub = Hub(root)
            kiro = KiroSession(sys.executable, root)
            kiro.transport = JsonRpcProcess([sys.executable, "-u", "-c", AGENT], root)
            codex = CodexSession(sys.executable, root)
            codex.transport = JsonRpcProcess([sys.executable, "-u", "-c", CODEX_AGENT], root, jsonrpc=False)
            for name, adapter, provider in (("kiro", kiro, "kiro"), ("codex", codex, "codex")):
                hub.lines[name] = deque(maxlen=2000)
                hub.responses[name] = ""
                hub.current_response[name] = ""
                hub.scroll[name] = 0
                hub.manager.add(name, lambda adapter=adapter: adapter, provider=provider)
            try:
                deadline = time.monotonic() + 8
                while any(s.status != "ready" for s in hub.manager.sessions.values()) and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(0.01)
                self.assertTrue(all(s.status == "ready" for s in hub.manager.sessions.values()))
                hub.selected = 0
                hub.submit("Kiro task")
                hub.selected = 1
                hub.submit("Codex task")
                while "approval-1" not in hub.manager.sessions["codex"].approvals and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(0.01)
                self.assertIn("approval-1", hub.manager.sessions["codex"].approvals)
                self.assertNotIn("Approved", "".join(hub.lines["codex"]))
                hub.submit("/approve approval-1 decline")
                while (not hub.responses["kiro"] or not hub.responses["codex"]) and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(0.01)
                self.assertEqual(hub.responses["kiro"], "Hello from fixture")
                self.assertEqual(hub.responses["codex"], "Declined")
                self.assertNotIn("foreign-kiro", "".join(hub.lines["kiro"]))
                self.assertNotIn("foreign-codex", "".join(hub.lines["codex"]))
                self.assertIn("[Unsupported provider request, rejected] fs/write_text_file", hub.lines["kiro"])
                hub.selected = 1
                self.assertTrue(hub.submit("/share kiro"))
                self.assertEqual(hub.share_draft, ("kiro", "codex", "Hello from fixture"))
            finally:
                hub.close()

    def test_real_stdio_session_through_inbox(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hub = Hub(root)
            adapter = KiroSession(sys.executable, root)
            adapter.transport = JsonRpcProcess([sys.executable, "-u", "-c", AGENT], root)
            from collections import deque
            hub.lines["fixture"] = deque(maxlen=2000)
            hub.responses["fixture"] = ""
            hub.current_response["fixture"] = ""
            hub.scroll["fixture"] = 0
            hub.manager.add("fixture", lambda: adapter, provider="kiro")
            try:
                deadline = time.monotonic() + 5
                while hub.manager.sessions["fixture"].status != "ready" and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(0.01)
                self.assertEqual(hub.manager.sessions["fixture"].status, "ready")
                self.assertTrue(hub.submit("/model m2"))
                while "[Provider confirmed model] m2" not in hub.lines["fixture"] and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(0.01)
                self.assertIn("[Provider confirmed model] m2", hub.lines["fixture"])
                hub.submit("Hello")
                while not hub.responses["fixture"] and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(0.01)
                self.assertEqual(hub.responses["fixture"], "Hello from fixture")
            finally:
                hub.close()
