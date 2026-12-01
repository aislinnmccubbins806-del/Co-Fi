"""Transport checks using an isolated local protocol fixture."""
import sys
import threading
import tempfile
import time
import unittest
from pathlib import Path

from companion_cli.hub.transport import JsonRpcProcess, RemoteRpcError, TransportError


class TransportTests(unittest.TestCase):
    def test_explicit_error_response_is_distinct_from_connection_failure(self):
        server = "import json,sys; m=json.loads(sys.stdin.readline()); print(json.dumps({'id':m['id'],'error':{'message':'rejected'}}),flush=True)"
        with tempfile.TemporaryDirectory() as directory:
            transport = JsonRpcProcess([sys.executable, "-u", "-c", server], Path(directory))
            transport.start()
            try:
                with self.assertRaises(RemoteRpcError) as captured:
                    transport.request("test", {}, timeout=5)
                self.assertEqual(captured.exception.message, "rejected")
            finally:
                transport.close()

    def test_closed_connection_rejects_writes_even_if_process_is_running(self):
        with tempfile.TemporaryDirectory() as directory:
            transport = JsonRpcProcess([sys.executable, "-u", "-c", "import time; time.sleep(30)"], Path(directory))
            transport.start()
            try:
                entered = threading.Event()
                errors = []
                def delayed_write():
                    entered.set()
                    try:
                        transport.notify("test", {})
                    except TransportError as error:
                        errors.append(str(error))
                transport._write_lock.acquire()
                writer = threading.Thread(target=delayed_write, daemon=True)
                try:
                    writer.start()
                    self.assertTrue(entered.wait(1))
                    transport._fail("simulated disconnect")
                finally:
                    transport._write_lock.release()
                writer.join(timeout=2)
                self.assertFalse(writer.is_alive())
                self.assertEqual(errors, ["Provider connection closed"])
                self.assertIsNone(transport.process.poll())
                with self.assertRaisesRegex(TransportError, "closed"):
                    transport.notify("test", {})
                with self.assertRaisesRegex(TransportError, "closed"):
                    transport.reply("request", result={})
            finally:
                transport.close()

    def test_close_does_not_wait_forever_for_blocked_provider_stdin(self):
        with tempfile.TemporaryDirectory() as directory:
            transport = JsonRpcProcess([sys.executable, "-u", "-c", "import time; time.sleep(30)"], Path(directory))
            transport.start()
            errors = []
            def send():
                try:
                    transport.notify("large", {"text": "x" * 900_000})
                except (TransportError, OSError, ValueError) as error:
                    errors.append(error)
            writer = threading.Thread(target=send, daemon=True)
            closer = threading.Thread(target=transport.close, daemon=True)
            try:
                writer.start()
                time.sleep(0.2)
                self.assertTrue(writer.is_alive())
                closer.start()
                closer.join(timeout=8)
                self.assertFalse(closer.is_alive(), "closing a blocked provider hung")
                writer.join(timeout=2)
                self.assertFalse(writer.is_alive())
                self.assertIsNotNone(transport.process.poll())
            finally:
                if transport.process.poll() is None:
                    transport.process.kill()
                writer.join(timeout=2)
                closer.join(timeout=2)
    def test_request_notification_and_server_request_are_separate(self):
        server = (
            "import json,sys\n"
            "for line in sys.stdin:\n"
            " m=json.loads(line)\n"
            " print(json.dumps({'method':'session/update','params':{'text':'working'}}),flush=True)\n"
            " print(json.dumps({'id':'approval-1','method':'session/request_permission','params':{}}),flush=True)\n"
            " print(json.dumps({'id':m['id'],'result':{'ok':True}}),flush=True)\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            transport = JsonRpcProcess([sys.executable, "-u", "-c", server], Path(directory))
            transport.start()
            try:
                self.assertEqual(transport.request("initialize", {}, timeout=5), {"ok": True})
                self.assertEqual(transport.events.get(timeout=5)["method"], "session/update")
                approval = transport.events.get(timeout=5)
                self.assertEqual(approval["id"], "approval-1")
                self.assertEqual(approval["method"], "session/request_permission")
            finally:
                transport.close()

    def test_process_exit_fails_pending_request(self):
        with tempfile.TemporaryDirectory() as directory:
            transport = JsonRpcProcess([sys.executable, "-u", "-c", "import sys; sys.stdin.readline()"], Path(directory))
            transport.start()
            try:
                with self.assertRaises(TransportError) as captured:
                    transport.request("initialize", {}, timeout=5)
                self.assertNotIsInstance(captured.exception, RemoteRpcError)
            finally:
                transport.close()

    def test_buffered_reader_handles_split_utf8_and_multiple_frames(self):
        server = r'''import json,sys,time
m=json.loads(sys.stdin.readline())
data=(json.dumps({'method':'update','params':{'text':'café'}},ensure_ascii=False)+'\n'+json.dumps({'id':m['id'],'result':{'ok':True}})+'\n').encode('utf-8')
cut=data.index(b'\xc3')+1
sys.stdout.buffer.write(data[:cut]); sys.stdout.buffer.flush(); time.sleep(.05)
sys.stdout.buffer.write(data[cut:]); sys.stdout.buffer.flush()
sys.stdin.readline()
'''
        with tempfile.TemporaryDirectory() as directory:
            transport = JsonRpcProcess([sys.executable, '-u', '-c', server], Path(directory))
            transport.start()
            try:
                self.assertEqual(transport.request('test', {}, timeout=5), {'ok': True})
                self.assertEqual(transport.events.get(timeout=5)['params']['text'], 'café')
            finally:
                transport.close()

    def test_buffered_reader_rejects_over_limit_incomplete_frame(self):
        server = "import sys,time; sys.stdin.readline(); sys.stdout.write('x'*257); sys.stdout.flush(); time.sleep(10)"
        with tempfile.TemporaryDirectory() as directory:
            transport = JsonRpcProcess([sys.executable, '-u', '-c', server], Path(directory), max_line=256)
            transport.start()
            try:
                with self.assertRaisesRegex(TransportError, 'oversized or incomplete'):
                    transport.request('test', {}, timeout=5)
            finally:
                transport.close()

    def test_close_returns_when_descendant_inherits_stdout(self):
        server = r'''import json,subprocess,sys
child="import pathlib,sys,time; p=pathlib.Path(sys.argv[1]); deadline=time.monotonic()+8;\nwhile not p.exists() and time.monotonic()<deadline: time.sleep(.02)\npathlib.Path(sys.argv[2]).write_text('done')"
subprocess.Popen([sys.executable,'-u','-c',child,sys.argv[1],sys.argv[2]],stderr=subprocess.DEVNULL)
print(json.dumps({'method':'child_started'}),flush=True)
sys.stdin.readline()
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            release, finished = root / 'release', root / 'finished'
            transport = JsonRpcProcess([sys.executable, '-u', '-c', server, str(release), str(finished)], root)
            transport.start()
            try:
                self.assertEqual(transport.events.get(timeout=5)['method'], 'child_started')
                started = time.monotonic()
                transport.close()
                self.assertLess(time.monotonic() - started, 5, 'closing inherited stdout blocked the caller')
            finally:
                release.touch()
                deadline = time.monotonic() + 5
                while not finished.exists() and time.monotonic() < deadline:
                    time.sleep(.02)
                self.assertTrue(finished.exists(), 'fixture descendant did not stop')
                transport.close()

    def test_invalid_provider_id_closes_connection_and_fails_pending_call(self):
        server = "import sys; sys.stdin.readline(); print('{\"id\":[],\"result\":{}}',flush=True)"
        with tempfile.TemporaryDirectory() as directory:
            transport = JsonRpcProcess([sys.executable, "-u", "-c", server], Path(directory))
            transport.start()
            try:
                with self.assertRaisesRegex(TransportError, "invalid message ID"):
                    transport.request("initialize", {}, timeout=5)
            finally:
                transport.close()

    def test_overflow_still_reports_disconnect(self):
        server = "import json; [print(json.dumps({'method':'tick'}),flush=True) for _ in range(1100)]"
        with tempfile.TemporaryDirectory() as directory:
            transport = JsonRpcProcess([sys.executable, "-u", "-c", server], Path(directory))
            transport.start()
            try:
                deadline = time.monotonic() + 5
                while not transport._closed and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertTrue(transport._closed)
                events = []
                while not transport.events.empty():
                    events.append(transport.events.get_nowait())
                self.assertEqual(events[-1]["method"], "cofai/transport_closed")
            finally:
                transport.close()

    def test_large_unread_events_exceed_byte_limit_and_disconnect(self):
        server = r'''import json,sys,time
sys.stdin.readline()
for _ in range(8): print(json.dumps({'method':'tick','params':{'text':'x'*900000}}),flush=True)
time.sleep(10)
'''
        with tempfile.TemporaryDirectory() as directory:
            transport = JsonRpcProcess([sys.executable, "-u", "-c", server], Path(directory))
            transport.start()
            try:
                with self.assertRaisesRegex(TransportError, "event buffer overflow"):
                    transport.request("work", {}, timeout=5)
                self.assertLessEqual(transport.events._bytes, 4 * 1024 * 1024)
                events = []
                while not events or events[-1].get("method") != "cofai/transport_closed":
                    events.append(transport.events.get(timeout=5))
                self.assertIn("buffer overflow", events[-1]["params"]["reason"])
                self.assertEqual(transport.events._bytes, 0)
            finally:
                transport.close()

    def test_stderr_diagnostic_is_bounded_and_redacts_common_secrets(self):
        server = "import sys; print('error: home directory not found token=secret',file=sys.stderr,flush=True)"
        with tempfile.TemporaryDirectory() as directory:
            transport = JsonRpcProcess([sys.executable, "-u", "-c", server], Path(directory))
            transport.start()
            try:
                event = transport.events.get(timeout=5)
                self.assertEqual(event["method"], "cofai/transport_closed")
                self.assertIn("home directory not found", event["params"]["diagnostic"])
                self.assertNotIn("secret", event["params"]["diagnostic"])
            finally:
                transport.close()

    def test_close_waits_briefly_for_startup_diagnostic(self):
        server = "import sys,time; time.sleep(0.05); print('startup explanation',file=sys.stderr,flush=True)"
        with tempfile.TemporaryDirectory() as directory:
            transport = JsonRpcProcess([sys.executable, "-u", "-c", server], Path(directory))
            transport.start()
            try:
                transport.close()
                event = transport.events.get(timeout=5)
                self.assertEqual(event["method"], "cofai/transport_closed")
                self.assertIn("startup explanation", event["params"]["diagnostic"])
            finally:
                transport.close()

    def test_closed_transport_cannot_start_later(self):
        with tempfile.TemporaryDirectory() as directory:
            transport = JsonRpcProcess([sys.executable], Path(directory))
            transport.close()
            with self.assertRaises(TransportError):
                transport.start()


if __name__ == "__main__":
    unittest.main()
