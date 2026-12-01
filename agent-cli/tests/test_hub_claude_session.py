"""Standalone Claude session behavior using local stream fixtures."""
import queue
import os
import sys
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from companion_cli.hub.claude import ClaudeSession
from companion_cli.hub.claude_transport import ClaudeStreamProcess
from companion_cli.hub.transport import TransportError


FIXTURE = r'''
import json, sys
session=sys.argv[1]
user_message_id=None
for line in sys.stdin:
    message=json.loads(line)
    if message.get("type")=="control_request" and message["request"]["subtype"]=="initialize":
        print(json.dumps({"type":"control_response","response":{"subtype":"success","request_id":message["request_id"],"response":{"session_state":"idle","current_permission_mode":"default"},"pending_permission_requests":[],"pending_user_dialog_requests":[]}}),flush=True)
    elif message.get("type")=="user":
        user_message_id=message["uuid"]
        print(json.dumps({"type":"system","subtype":"init","session_id":session}),flush=True)
        print(json.dumps({"type":"control_request","request_id":"p1","request":{"subtype":"can_use_tool","tool_name":"Read","tool_use_id":"tool-1","input":{"path":"file.txt"}}}),flush=True)
    elif message.get("type")=="control_response":
        behavior=message["response"]["response"]["behavior"]
        print(json.dumps({"type":"result","subtype":"success","is_error":behavior!="allow","session_id":session,"user_message_uuid":user_message_id}),flush=True)
'''


class ClaudeSessionTests(unittest.TestCase):
    def test_stale_cancellation_is_ignored_and_reused_id_is_ambiguous(self):
        with tempfile.TemporaryDirectory() as directory:
            session = ClaudeSession(sys.executable, Path(directory))
            session.session_confirmed = True
            def request(tool):
                return {'type': 'control_request', 'request_id': 'same', 'request': {
                    'subtype': 'can_use_tool', 'tool_name': 'Read', 'tool_use_id': tool, 'input': {}}}
            cancellation = {'type': 'control_cancel_request', 'request_id': 'same'}
            with patch.object(session.transport, '_send'):
                session.transport.events.put(request('old'))
                session.next_event(timeout=1)
                session.respond_permission('same', 'deny')
                session.transport.events.put(cancellation)
                self.assertEqual(session.translate_event(session.next_event(timeout=1)), [])
                session.transport.events.put(request('new'))
                session.next_event(timeout=1)
                session.transport.events.put(cancellation)
                translated = session.translate_event(session.next_event(timeout=1))
                self.assertEqual(translated[0]['method'], 'cofai/claude_permission_cancelled')
                session.transport.events.put(request('third'))
                session.next_event(timeout=1)
                session.respond_permission('same', 'deny')
                session.transport.events.put(request('fourth'))
                session.next_event(timeout=1)
                session.transport.events.put(cancellation)
                with self.assertRaisesRegex(TransportError, 'ambiguous'):
                    session.next_event(timeout=1)

    def test_manager_stops_on_ambiguous_claude_permission_cancellation(self):
        from companion_cli.hub.manager import SessionManager
        with tempfile.TemporaryDirectory() as directory:
            adapter = ClaudeSession(sys.executable, Path(directory))
            adapter.session_confirmed = True
            manager = SessionManager()
            def request(tool):
                return {'type': 'control_request', 'request_id': 'same', 'request': {
                    'subtype': 'can_use_tool', 'tool_name': 'Read', 'tool_use_id': tool, 'input': {}}}
            with patch.object(adapter, 'start', return_value=adapter.session_id), \
                 patch.object(adapter, 'close'), patch.object(adapter.transport, '_send') as send:
                live = manager.add('one', lambda: adapter, provider='claude')
                def wait_for(predicate):
                    deadline = time.monotonic() + 5
                    while time.monotonic() < deadline:
                        if predicate(): return
                        time.sleep(.01)
                    self.fail(f'Timed out; state={live.status}, approvals={live.approvals}')
                try:
                    wait_for(lambda: live.status == 'ready')
                    adapter.transport.events.put(request('old'))
                    wait_for(lambda: 'same' in live.approvals)
                    manager.respond_permission('one', 'same', 'deny')
                    adapter.transport.events.put(request('new'))
                    wait_for(lambda: 'same' in live.approvals)
                    adapter.transport.events.put({'type': 'control_cancel_request', 'request_id': 'same'})
                    wait_for(lambda: live.status == 'error')
                    self.assertFalse(live.approvals)
                    self.assertEqual(send.call_count, 1)
                    with self.assertRaises(ValueError):
                        manager.respond_permission('one', 'same', 'allow')
                finally:
                    manager.close()

    def test_cancel_waits_for_user_write_and_does_not_hit_next_turn(self):
        from companion_cli.hub.claude_permissions import ClaudePermissionGate
        from companion_cli.hub.rust_claude_transport import RustClaudeStreamProcess
        fixture = r'''
import json,sys
session,logpath=sys.argv[1:3]
active=None
def send(m): print(json.dumps(m),flush=True)
for line in sys.stdin:
 m=json.loads(line)
 kind=m.get('type')
 subtype=m.get('request',{}).get('subtype')
 with open(logpath,'a',encoding='utf-8') as f: f.write((subtype or kind)+'\n')
 if subtype=='initialize':
  send({'type':'control_response','response':{'subtype':'success','request_id':m['request_id'],'response':{'session_state':'idle','current_permission_mode':'default'}}})
 elif kind=='user':
  active=m['uuid']
  send({'type':'system','subtype':'init','session_id':session})
  if m['message']['content']=='second':
   send({'type':'result','subtype':'success','is_error':False,'session_id':session,'user_message_uuid':active,'result':'second done'})
 elif subtype=='interrupt':
  send({'type':'result','subtype':'error_during_execution','terminal_reason':'aborted_streaming','is_error':True,'session_id':session,'user_message_uuid':active})
  send({'type':'control_response','response':{'subtype':'success','request_id':m['request_id'],'response':{}}})
'''
        modes = ["python"] + (["rust"] if os.environ.get("COFAI_RUST_PROVIDER_TEST") else [])
        for mode in modes:
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                session = ClaudeSession(sys.executable, root)
                args = [sys.executable, "-u", "-c", fixture, session.session_id, str(root / "calls")]
                session.transport = (ClaudeStreamProcess(args, root) if mode == "python" else
                    RustClaudeStreamProcess(Path(os.environ["COFAI_RUST_PROVIDER_TEST"]), args, root))
                session.permissions = ClaudePermissionGate(session.transport)
                entered, release = threading.Event(), threading.Event()
                original_send = session.transport.send_user
                def delayed_send(*args, **kwargs):
                    entered.set()
                    if not release.wait(5):
                        raise RuntimeError("test did not release send")
                    return original_send(*args, **kwargs)
                session.transport.send_user = delayed_send
                results, cancelled = queue.Queue(), queue.Queue()
                worker = interrupt = None
                try:
                    session.start()
                    session.prepare_prompt()
                    worker = threading.Thread(target=lambda: results.put(session.prompt("first", timeout=5)))
                    worker.start()
                    self.assertTrue(entered.wait(5))
                    interrupt = threading.Thread(target=lambda: cancelled.put(session.cancel()))
                    interrupt.start()
                    time.sleep(.1)
                    self.assertTrue(interrupt.is_alive())
                    self.assertEqual((root / "calls").read_text().splitlines(), ["initialize"])
                    release.set()
                    self.assertEqual(session.next_event(timeout=5)["subtype"], "init")
                    self.assertEqual(session.next_event(timeout=5)["type"], "result")
                    worker.join(5)
                    interrupt.join(5)
                    self.assertFalse(worker.is_alive())
                    self.assertFalse(interrupt.is_alive())
                    self.assertEqual(results.get_nowait()["outcome"], "stopped")
                    self.assertTrue(cancelled.get_nowait())
                    worker = threading.Thread(target=lambda: results.put(session.prompt("second", timeout=5)))
                    worker.start()
                    self.assertEqual(session.next_event(timeout=5)["subtype"], "init")
                    self.assertEqual(session.next_event(timeout=5)["type"], "result")
                    worker.join(5)
                    self.assertEqual(results.get_nowait()["outcome"], "completed")
                    self.assertEqual((root / "calls").read_text().splitlines(), ["initialize", "user", "interrupt", "user"])
                finally:
                    release.set()
                    session.close()
                    if worker: worker.join(5)
                    if interrupt: interrupt.join(5)

    @unittest.skipUnless(os.environ.get("COFAI_RUST_PROVIDER_TEST"), "Rust provider service not configured")
    def test_rust_stream_session_waits_for_explicit_permission_denial(self):
        from companion_cli.hub.claude_permissions import ClaudePermissionGate
        from companion_cli.hub.rust_claude_transport import RustClaudeStreamProcess
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.dict(os.environ, {"COFAI_EXPERIMENTAL_RUST_PROVIDER_SERVICE": os.environ["COFAI_RUST_PROVIDER_TEST"]}):
                session = ClaudeSession(sys.executable, root)
                self.assertIsInstance(session.transport, RustClaudeStreamProcess)
            session.transport = RustClaudeStreamProcess(Path(os.environ["COFAI_RUST_PROVIDER_TEST"]),
                [sys.executable, "-u", "-c", FIXTURE, session.session_id], root)
            session.permissions = ClaudePermissionGate(session.transport)
            results = queue.Queue()
            worker = None
            try:
                self.assertEqual(session.start(), session.session_id)
                worker = threading.Thread(target=lambda: results.put(session.prompt("work", timeout=5)))
                worker.start()
                self.assertEqual(session.next_event(timeout=5)["subtype"], "init")
                self.assertEqual(session.next_event(timeout=5)["request_id"], "p1")
                self.assertTrue(results.empty())
                session.respond_permission("p1", "deny")
                self.assertEqual(session.next_event(timeout=5)["type"], "result")
                worker.join(timeout=5)
                self.assertFalse(worker.is_alive())
                self.assertEqual(results.get_nowait()["outcome"], "error")
            finally:
                session.close()
                if worker is not None:
                    worker.join(timeout=5)

    def test_startup_model_is_explicit_and_validated(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            session = ClaudeSession(sys.executable, root, model="example-model")
            permission_index = session.transport.argv.index("--permission-prompt-tool")
            self.assertEqual(session.transport.argv[permission_index + 1], "stdio")
            index = session.transport.argv.index("--model")
            self.assertEqual(session.transport.argv[index + 1], "example-model")
            for model in ("", " model ", "-bad", "bad\nmodel", "x" * 257):
                with self.subTest(model=model), self.assertRaises(ValueError):
                    ClaudeSession(sys.executable, root, model=model)

    def test_startup_model_snapshot_is_provider_supplied_and_bounded(self):
        with tempfile.TemporaryDirectory() as directory:
            session = ClaudeSession(sys.executable, Path(directory))
            payload = {"response": {"current_permission_mode": "default", "session_state": "idle",
                                    "models": [{"value": "provider-model", "displayName": "Provider model"}]}}
            with patch.object(session.transport, "start"), patch.object(session.transport, "control_response", return_value=payload):
                session.start()
                result = session.list_models()
                self.assertEqual(result, {"models": [{"id": "provider-model", "name": "Provider model"}], "source": "startup", "has_more": False})
                result["models"].clear()
                self.assertEqual(len(session.list_models()["models"]), 1)

    def test_invalid_or_missing_startup_models_are_not_invented(self):
        with tempfile.TemporaryDirectory() as directory:
            for models in (None, [{"value": "bad\nmodel", "displayName": "bad"}], [{}] * 501):
                session = ClaudeSession(sys.executable, Path(directory))
                payload = {"response": {"current_permission_mode": "default", "session_state": "idle", "models": models}}
                with self.subTest(models=models), patch.object(session.transport, "start"), patch.object(session.transport, "control_response", return_value=payload):
                    session.start()
                    with self.assertRaisesRegex(ValueError, "usable startup model list"):
                        session.list_models()

    def test_set_model_sends_explicit_control_and_propagates_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            session = ClaudeSession(sys.executable, Path(directory))
            with patch.object(session.transport, "control") as control:
                session.set_model("sonnet")
                control.assert_called_once_with({"subtype": "set_model", "model": "sonnet"})
                with self.assertRaises(ValueError):
                    session.set_model("-unsafe")
                control.assert_called_once()
                control.side_effect = TransportError("unknown outcome")
                with self.assertRaises(TransportError):
                    session.set_model("other")

    def test_interrupt_result_uses_provider_abort_as_stopped(self):
        with tempfile.TemporaryDirectory() as directory:
            session = ClaudeSession(sys.executable, Path(directory))
            session.session_confirmed = True
            session._turn_active = True
            session._phase = "sent"
            session._active_message_id = str(uuid.uuid4())
            with patch.object(session.transport, "control") as control:
                session.cancel()
                control.assert_called_once_with({"subtype": "interrupt"})
            session.transport.events.put({"type": "result", "subtype": "error_during_execution", "is_error": True,
                                          "terminal_reason": "aborted_streaming", "session_id": session.session_id,
                                          "user_message_uuid": session._active_message_id})
            session.next_event(timeout=1)
            self.assertEqual(session._results.get_nowait()["outcome"], "stopped")

    def test_permission_and_result_require_provider_events_and_explicit_choice(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            session = ClaudeSession(sys.executable, root)
            session.transport = ClaudeStreamProcess([sys.executable, "-u", "-c", FIXTURE, session.session_id], root)
            from companion_cli.hub.claude_permissions import ClaudePermissionGate
            session.permissions = ClaudePermissionGate(session.transport)
            result = queue.Queue()
            try:
                self.assertEqual(session.start(), session.session_id)
                self.assertFalse(session.session_confirmed)
                worker = threading.Thread(target=lambda: result.put(session.prompt("work", timeout=5)))
                worker.start()
                self.assertEqual(session.next_event(timeout=5)["subtype"], "init")
                self.assertTrue(session.session_confirmed)
                request = session.next_event(timeout=5)
                self.assertEqual(request["request_id"], "p1")
                self.assertTrue(result.empty())
                session.respond_permission("p1", "deny")
                self.assertEqual(session.next_event(timeout=5)["type"], "result")
                worker.join(timeout=5)
                self.assertFalse(worker.is_alive())
                self.assertEqual(result.get_nowait()["outcome"], "error")
            finally:
                session.close()

    def test_resume_rejects_unknown_or_pending_request_state(self):
        with tempfile.TemporaryDirectory() as directory:
            session = ClaudeSession(sys.executable, Path(directory), resume_id=str(uuid.uuid4()))
            with patch.object(session.transport, "start"), patch.object(session.transport, "close") as close:
                for envelope in ({"response": {"session_state": "idle", "current_permission_mode":"default"}},
                                 {"response": {"current_permission_mode":"default"}, "pending_permission_requests": [], "pending_user_dialog_requests": []},
                                 {"response": {"session_state": "requires_action", "current_permission_mode":"default"}, "pending_permission_requests": [], "pending_user_dialog_requests": []},
                                 {"response": {"session_state": "idle", "current_permission_mode":"default"}, "pending_permission_requests": [{}], "pending_user_dialog_requests": []},
                                 {"response": {"session_state": "idle", "current_permission_mode":"bypassPermissions"}, "pending_permission_requests": [], "pending_user_dialog_requests": []}):
                    with self.subTest(envelope=envelope), patch.object(session.transport, "control_response", return_value=envelope):
                        with self.assertRaises(TransportError):
                            session.start()
                self.assertEqual(close.call_count, 5)

    def test_resume_history_is_bounded_and_unavailable_control_is_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            envelope = {"response": {"session_state": "idle", "current_permission_mode": "default"},
                        "pending_permission_requests": [], "pending_user_dialog_requests": []}
            session = ClaudeSession(sys.executable, Path(directory), resume_id=str(uuid.uuid4()))
            with patch.object(session.transport, "start"), patch.object(session.transport, "control_response", return_value=envelope), patch.object(session.transport, "control", return_value={"text": "x" * 100_001}):
                session.start()
                event = session.transport.events.get_nowait()
                self.assertEqual(event["type"], "cofai_resume_history")
                self.assertEqual(len(event["text"]), 100_000)
                self.assertTrue(event["truncated"])
            session = ClaudeSession(sys.executable, Path(directory), resume_id=str(uuid.uuid4()))
            with patch.object(session.transport, "start"), patch.object(session.transport, "control_response", return_value=envelope), patch.object(session.transport, "control", side_effect=TransportError("unsupported")):
                session.start()
                self.assertEqual(session.transport.events.get_nowait()["type"], "cofai_resume_history_unavailable")

    def test_timeout_forbids_silent_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            session = ClaudeSession(sys.executable, Path(directory))
            with patch.object(session.transport, "send_user") as send:
                with self.assertRaisesRegex(TransportError, "outcome is unknown"):
                    session.prompt("first", timeout=0.01)
                with self.assertRaisesRegex(TransportError, "outcome is unknown"):
                    session.prompt("second", timeout=0.01)
                send.assert_called_once()

    def test_mismatched_session_cannot_confirm_or_complete(self):
        with tempfile.TemporaryDirectory() as directory:
            session = ClaudeSession(sys.executable, Path(directory))
            session.transport.events.put({"type": "system", "subtype": "init", "session_id": str(uuid.uuid4())})
            with self.assertRaises(TransportError):
                session.next_event(timeout=1)
            self.assertFalse(session.session_confirmed)

    def test_result_must_match_active_user_message(self):
        with tempfile.TemporaryDirectory() as directory:
            session = ClaudeSession(sys.executable, Path(directory))
            session.session_confirmed = True
            session._turn_active = True
            session._active_message_id = str(uuid.uuid4())
            session.transport.events.put({"type": "result", "subtype": "success", "is_error": False,
                                          "session_id": session.session_id, "user_message_uuid": str(uuid.uuid4())})
            with self.assertRaisesRegex(TransportError, "active user message"):
                session.next_event(timeout=1)
            self.assertIn("failure", session._results.get_nowait())

    def test_duplicate_result_is_rejected_even_after_first_is_consumed(self):
        with tempfile.TemporaryDirectory() as directory:
            session = ClaudeSession(sys.executable, Path(directory))
            session.session_confirmed = True
            session._turn_active = True
            session._active_message_id = str(uuid.uuid4())
            event = {"type": "result", "subtype": "success", "is_error": False,
                     "session_id": session.session_id, "user_message_uuid": session._active_message_id}
            session.transport.events.put(event)
            session.next_event(timeout=1)
            self.assertEqual(session._results.get_nowait()["outcome"], "completed")
            session.transport.events.put(event)
            with self.assertRaisesRegex(TransportError, "multiple results"):
                session.next_event(timeout=1)
