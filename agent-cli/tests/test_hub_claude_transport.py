"""Claude stream control transport tests with local subprocess fixtures."""
import os
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

from companion_cli.hub.claude_transport import ClaudeStreamProcess
from companion_cli.hub.transport import TransportError


class ClaudeTransportTests(unittest.TestCase):
    def test_split_utf8_stream_event_and_control_response_stay_separate(self):
        from companion_cli.hub.rust_claude_transport import RustClaudeStreamProcess
        fixture = r'''import json,sys,time
m=json.loads(sys.stdin.readline())
event={'type':'stream_event','text':'café'}
response={'type':'control_response','response':{'subtype':'success','request_id':m['request_id'],'response':{'ok':True}}}
data=(json.dumps(event,ensure_ascii=False)+'\n'+json.dumps(response)+'\n').encode('utf-8')
cut=data.index(b'\xc3')+1
sys.stdout.buffer.write(data[:cut]); sys.stdout.buffer.flush(); time.sleep(.05)
sys.stdout.buffer.write(data[cut:]); sys.stdout.buffer.flush()
sys.stdin.readline()
'''
        modes = ['python'] + (['rust'] if os.environ.get('COFAI_RUST_PROVIDER_TEST') else [])
        for mode in modes:
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                argv = [sys.executable, '-u', '-c', fixture]
                transport = (ClaudeStreamProcess(argv, root) if mode == 'python' else
                             RustClaudeStreamProcess(Path(os.environ['COFAI_RUST_PROVIDER_TEST']), argv, root))
                transport.start()
                try:
                    self.assertEqual(transport.control({'subtype': 'initialize'}, timeout=5), {'ok': True})
                    self.assertEqual(transport.events.get(timeout=5)['text'], 'café')
                finally:
                    transport.close()

    def test_large_unread_stream_events_exceed_byte_limit_and_disconnect(self):
        fixture = r'''import json,sys,time
sys.stdin.readline()
for _ in range(8): print(json.dumps({'type':'stream_event','text':'x'*900000}),flush=True)
time.sleep(10)
'''
        with tempfile.TemporaryDirectory() as directory:
            transport = ClaudeStreamProcess([sys.executable, "-u", "-c", fixture], Path(directory))
            transport.start()
            try:
                with self.assertRaisesRegex(TransportError, "event buffer overflow"):
                    transport.control({"subtype": "initialize"}, timeout=5)
                self.assertLessEqual(transport.events._bytes, 4 * 1024 * 1024)
                events = []
                while not events or events[-1].get("method") != "cofai/transport_closed":
                    events.append(transport.events.get(timeout=5))
                self.assertIn("buffer overflow", events[-1]["params"]["reason"])
                self.assertEqual(transport.events._bytes, 0)
            finally:
                transport.close()

    def test_full_control_response_preserves_pending_requests(self):
        fixture = r'''
import json, sys
message=json.loads(sys.stdin.readline())
response={"subtype":"success","request_id":message["request_id"],"response":{},"pending_permission_requests":[{"type":"control_request","request_id":"p1"}],"pending_user_dialog_requests":[]}
print(json.dumps({"type":"control_response","response":response}),flush=True)
'''
        with tempfile.TemporaryDirectory() as directory:
            transport = ClaudeStreamProcess([sys.executable, "-u", "-c", fixture], Path(directory))
            transport.start()
            try:
                response = transport.control_response({"subtype": "initialize"}, timeout=5)
                self.assertEqual(response["pending_permission_requests"][0]["request_id"], "p1")
                self.assertEqual(response["pending_user_dialog_requests"], [])
            finally:
                transport.close()

    def test_user_record_is_not_sent_after_disconnect(self):
        with tempfile.TemporaryDirectory() as directory:
            transport = ClaudeStreamProcess([sys.executable, "-u", "-c", "import time; time.sleep(30)"], Path(directory))
            transport.start()
            try:
                transport._fail("simulated disconnect")
                with self.assertRaisesRegex(TransportError, "closed"):
                    transport.send_user("do not send", str(uuid.uuid4()))
            finally:
                transport.close()

    def test_user_record_requires_text_and_canonical_session_id(self):
        fixture = r'''
import json, sys
message=json.loads(sys.stdin.readline())
print(json.dumps({"type":"echo", "record":message}),flush=True)
'''
        with tempfile.TemporaryDirectory() as directory:
            transport = ClaudeStreamProcess([sys.executable, "-u", "-c", fixture], Path(directory))
            transport.start()
            try:
                with self.assertRaises(ValueError):
                    transport.send_user("hello", "not-a-uuid")
                with self.assertRaises(ValueError):
                    transport.send_user(" ", str(uuid.uuid4()))
                session_id = str(uuid.uuid4())
                transport.send_user("hello", session_id)
                record = transport.events.get(timeout=5)["record"]
                self.assertEqual(record, {"type": "user", "message": {"role": "user", "content": "hello"},
                                          "parent_tool_use_id": None, "session_id": session_id})
            finally:
                transport.close()

    def test_control_response_and_provider_request_are_separate(self):
        fixture = r'''
import json, sys
for line in sys.stdin:
    message = json.loads(line)
    if message.get("type") == "control_request":
        print(json.dumps({"type":"control_request","request_id":"provider-1","request":{"subtype":"can_use_tool"}}),flush=True)
        print(json.dumps({"type":"control_response","response":{"subtype":"success","request_id":message["request_id"],"response":{"ok":True}}}),flush=True)
    else:
        print(json.dumps({"type":"unexpected_reply"}),flush=True)
'''
        with tempfile.TemporaryDirectory() as directory:
            transport = ClaudeStreamProcess([sys.executable, "-u", "-c", fixture], Path(directory))
            transport.start()
            try:
                self.assertEqual(transport.control({"subtype": "initialize"}, timeout=5), {"ok": True})
                request = transport.events.get(timeout=5)
                self.assertEqual(request["request_id"], "provider-1")
                self.assertEqual(request["request"]["subtype"], "can_use_tool")
                self.assertTrue(transport.events.empty())
            finally:
                transport.close()

    def test_control_errors_are_not_success(self):
        fixture = r'''
import json, sys
message=json.loads(sys.stdin.readline())
print(json.dumps({"type":"control_response","response":{"subtype":"error","request_id":message["request_id"],"error":"unsupported"}}),flush=True)
'''
        with tempfile.TemporaryDirectory() as directory:
            transport = ClaudeStreamProcess([sys.executable, "-u", "-c", fixture], Path(directory))
            transport.start()
            try:
                with self.assertRaisesRegex(TransportError, "unsupported"):
                    transport.control({"subtype": "unknown"}, timeout=5)
            finally:
                transport.close()

    def test_bad_control_response_id_fails_closed(self):
        fixture = r'''
import json, sys
sys.stdin.readline()
print(json.dumps({"type":"control_response","response":{"subtype":"success","request_id":[]}}),flush=True)
'''
        with tempfile.TemporaryDirectory() as directory:
            transport = ClaudeStreamProcess([sys.executable, "-u", "-c", fixture], Path(directory))
            transport.start()
            try:
                with self.assertRaisesRegex(TransportError, "invalid control response ID"):
                    transport.control({"subtype": "initialize"}, timeout=5)
            finally:
                transport.close()
