"""Opt-in checks against the real experimental Rust provider service."""
import os
import queue
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from companion_cli.hub.rust_provider_transport import RustProviderTransport, _BoundedEventQueue
from companion_cli.hub.kiro import KiroSession
from companion_cli.hub.manager import SessionManager
from companion_cli.hub.transport import JsonRpcProcess, RemoteRpcError, TransportError

SERVICE = os.environ.get("COFAI_RUST_PROVIDER_TEST")
FIXTURE = r'''import json,sys
def send(value): print(json.dumps(value), flush=True)
for line in sys.stdin:
    message=json.loads(line)
    method=message.get('method')
    if method=='work':
        send({'method':'update','params':{'text':'prior'}})
        send({'id':message['id'],'result':{'done':True}})
        send({'id':'approval','method':'permission','params':{}})
    elif method=='reject':
        send({'id':message['id'],'error':{'message':'provider rejected'}})
    elif message.get('id')=='approval':
        send({'method':'decision','params':message.get('result')})
'''


class EventQueueTests(unittest.TestCase):
    def test_disconnect_retries_when_consumer_drains_between_full_and_eviction(self):
        class ConcurrentDrain:
            def __init__(self):
                self.calls = 0
                self.event = None
            def put_nowait(self, item):
                self.calls += 1
                if self.calls == 1:
                    raise queue.Full
                self.event = item
            def get_nowait(self):
                raise queue.Empty
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            transports = (JsonRpcProcess([sys.executable], root),
                          RustProviderTransport(Path(sys.executable), [sys.executable], root))
            for transport in transports:
                with self.subTest(transport=type(transport).__name__):
                    events = ConcurrentDrain()
                    transport.events = events
                    transport._fail("x" * 10_000)
                    self.assertEqual(events.calls, 2)
                    self.assertEqual(events.event["method"], "cofai/transport_closed")
                    self.assertEqual(len(events.event["params"]["reason"]), 2048)
                    transport.close()

    def test_total_payload_bound_releases_space_and_accepts_internal_barriers(self):
        events = _BoundedEventQueue(maxsize=1024)
        payload = {'method': 'update', 'params': {'text': 'x' * 1_048_000}}
        for _ in range(4):
            events.put_nowait(payload)
        with self.assertRaises(queue.Full):
            events.put_nowait(payload)
        events.get_nowait()
        events.put_nowait(payload)
        barrier = threading.Event()
        events.put_nowait({'method': 'cofai/internal_barrier', '_barrier': barrier})
        for _ in range(4):
            events.get_nowait()
        self.assertIs(events.get_nowait()['_barrier'], barrier)


@unittest.skipUnless(SERVICE, "Rust provider service not configured")
class RustProviderTransportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.transport = RustProviderTransport(Path(SERVICE), [sys.executable, '-u', '-c', FIXTURE], Path(self.temp.name))
        self.transport.start()
        self.addCleanup(self.transport.close)

    def test_events_precede_response_and_permission_reply_is_explicit(self):
        self.assertEqual(self.transport.request('work', {}, timeout=5), {'done': True})
        self.assertEqual(self.transport.events.get(timeout=5)['method'], 'update')
        request = self.transport.events.get(timeout=5)
        self.assertEqual(request['id'], 'approval')
        self.transport.reply(request['id'], result={'decision': 'deny'})
        self.assertEqual(self.transport.events.get(timeout=5)['params']['decision'], 'deny')

    def test_valid_near_limit_provider_event_survives_service_framing(self):
        self.transport.close()
        code = r'''import json,sys
for line in sys.stdin:
 m=json.loads(line)
 event={'method':'update','params':{'text':''}}
 base=json.dumps(event,separators=(',',':'))
 event['params']['text']='x'*(1048570-len(base)-1)
 print(json.dumps(event,separators=(',',':')),flush=True)
 print(json.dumps({'id':m['id'],'result':{'ok':True}}),flush=True)
'''
        transport = RustProviderTransport(Path(SERVICE), [sys.executable, '-u', '-c', code], Path(self.temp.name))
        transport.start()
        self.addCleanup(transport.close)
        self.assertEqual(transport.request('work', {}, timeout=10), {'ok': True})
        self.assertGreater(len(transport.events.get(timeout=5)['params']['text']), 1_000_000)

    def test_outgoing_near_limit_frame_is_delivered_and_provider_limit_remains(self):
        self.transport.close()
        code = r'''import json,sys
for line in sys.stdin:
 m=json.loads(line)
 print(json.dumps({'id':m['id'],'result':{'length':len(m['params']['text'])}}),flush=True)
'''
        transport = RustProviderTransport(Path(SERVICE), [sys.executable, '-u', '-c', code], Path(self.temp.name))
        transport.start()
        self.addCleanup(transport.close)
        self.assertEqual(transport.request('work', {'text': 'x' * 1_048_500}, timeout=10), {'length': 1_048_500})
        with self.assertRaises(TransportError):
            transport.request('work', {'text': 'x' * 1_050_000}, timeout=10)
        self.assertEqual(transport.request('work', {'text': 'ok'}, timeout=5), {'length': 2})

    def test_unconsumed_large_event_burst_fails_closed(self):
        self.transport.close()
        code = r'''import json,sys,time
sys.stdin.readline()
for _ in range(9): print(json.dumps({'method':'update','params':{'text':'x'*900000}}),flush=True)
time.sleep(10)
'''
        transport = RustProviderTransport(Path(SERVICE), [sys.executable, '-u', '-c', code], Path(self.temp.name))
        transport.start()
        self.addCleanup(transport.close)
        transport.notify('burst', {})
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            with transport.events.mutex:
                disconnected = any(item.get('method') == 'cofai/transport_closed' for item in transport.events.queue)
            if disconnected: break
            time.sleep(.02)
        self.assertIsNotNone(transport._failure)
        self.assertTrue(disconnected)
        with transport.events.mutex:
            self.assertLessEqual(transport.events._bytes, 4 * 1024 * 1024)
        events = []
        while not transport.events.empty(): events.append(transport.events.get_nowait())
        self.assertEqual(events[-1]['method'], 'cofai/transport_closed')

    def test_explicit_provider_error_is_distinct_from_service_failure(self):
        with self.assertRaises(RemoteRpcError) as error:
            self.transport.request('reject', {}, timeout=5)
        self.assertEqual(error.exception.message, 'provider rejected')
        with self.assertRaises(TransportError) as error:
            self.transport._call('not-a-service-method', {})
        self.assertNotIsInstance(error.exception, RemoteRpcError)

    def test_close_rejects_further_work(self):
        self.transport.close()
        with self.assertRaises(TransportError):
            self.transport.notify('work', {})

    def test_service_exit_fails_pending_request_without_claiming_success(self):
        self.transport.close()
        code = r'''import json,sys,time
for line in sys.stdin:
 m=json.loads(line)
 print(json.dumps({'method':'received','params':{}}),flush=True)
 time.sleep(30)
'''
        transport = RustProviderTransport(Path(SERVICE), [sys.executable, '-u', '-c', code], Path(self.temp.name))
        transport.start()
        self.addCleanup(transport.close)
        outcomes = queue.Queue()
        def request():
            try:
                outcomes.put(transport.request('work', {}, timeout=20))
            except Exception as error:
                outcomes.put(error)
        worker = threading.Thread(target=request, daemon=True)
        worker.start()
        self.assertEqual(transport.events.get(timeout=5)['method'], 'received')
        transport._service.process.kill()
        outcome = outcomes.get(timeout=8)
        self.assertIsInstance(outcome, TransportError)
        self.assertNotIsInstance(outcome, RemoteRpcError)
        self.assertEqual(transport.events.get(timeout=5)['method'], 'cofai/transport_closed')
        with self.assertRaises(TransportError):
            transport.request('work', {}, timeout=5)
        worker.join(timeout=2)
        self.assertFalse(worker.is_alive())

    def test_final_update_reaches_manager_before_rust_backed_turn_completes(self):
        self.transport.close()
        code = r'''import json,sys
for line in sys.stdin:
 m=json.loads(line); method=m.get('method')
 if method=='initialize': result={'protocolVersion':1,'agentCapabilities':{}}
 elif method=='session/new': result={'sessionId':'fixture-session'}
 elif method=='session/prompt':
  print(json.dumps({'method':'session/update','params':{'sessionId':'fixture-session','update':{'sessionUpdate':'agent_message_chunk','content':{'type':'text','text':'final update'}}}}),flush=True)
  result={'stopReason':'end_turn'}
 else: continue
 print(json.dumps({'id':m['id'],'result':result}),flush=True)
'''
        root = Path(self.temp.name)
        adapter = KiroSession(sys.executable, root)
        adapter.transport = RustProviderTransport(Path(SERVICE), [sys.executable, '-u', '-c', code], root)
        original_next = adapter.next_event
        entered, release = threading.Event(), threading.Event()
        def delayed_next(timeout=None):
            event = original_next(timeout=timeout)
            if event.get('method') == 'session/update':
                entered.set()
                if not release.wait(5):
                    raise RuntimeError('test event release timed out')
            return event
        adapter.next_event = delayed_next
        manager = SessionManager()
        self.addCleanup(manager.close)
        session = manager.add('ordered', lambda: adapter, provider='kiro')
        try:
            deadline = time.monotonic() + 8
            while session.status != 'ready' and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertEqual(session.status, 'ready')
            while not session.events.empty():
                session.events.get_nowait()
            manager.send('ordered', 'work')
            self.assertTrue(entered.wait(5))
            time.sleep(.1)
            self.assertTrue(session.busy)
            self.assertFalse(any(event.get('type') == 'completed' for event in list(session.events.queue)))
            release.set()
            update = session.events.get(timeout=5)
            completion = session.events.get(timeout=5)
            self.assertEqual(update['type'], 'provider_event')
            self.assertEqual(update['message']['params']['update']['content']['text'], 'final update')
            self.assertEqual(completion['type'], 'completed')
        finally:
            release.set()

    def test_provider_stderr_is_classified_without_exposing_its_contents(self):
        self.transport.close()
        code = "import sys; sys.stdin.readline(); print('home directory unavailable token=topsecret', file=sys.stderr, flush=True)"
        transport = RustProviderTransport(Path(SERVICE), [sys.executable, '-u', '-c', code], Path(self.temp.name))
        transport.start()
        self.addCleanup(transport.close)
        with self.assertRaises(TransportError) as error:
            transport.request('work', {}, timeout=5)
        self.assertIn('home directory', str(error.exception))
        self.assertNotIn('topsecret', str(error.exception))
        event = transport.events.get(timeout=5)
        self.assertEqual(event['method'], 'cofai/transport_closed')
        self.assertIn('home directory', event['params']['diagnostic'])
        self.assertNotIn('topsecret', str(event))

    def test_hub_reports_safe_diagnostic_when_provider_startup_fails(self):
        self.transport.close()
        code = "import sys; sys.stdin.readline(); print('home directory unavailable token=topsecret', file=sys.stderr, flush=True)"
        root = Path(self.temp.name)
        adapter = KiroSession(sys.executable, root)
        adapter.transport = RustProviderTransport(Path(SERVICE), [sys.executable, '-u', '-c', code], root)
        manager = SessionManager()
        self.addCleanup(manager.close)
        session = manager.add('diagnostic', lambda: adapter, provider='kiro')
        deadline = time.monotonic() + 5
        observed = []
        while time.monotonic() < deadline:
            try:
                observed.append(session.events.get(timeout=0.1))
            except queue.Empty:
                pass
            if any('home directory' in str(event) for event in observed):
                break
        self.assertIn('home directory', str(observed))
        self.assertNotIn('topsecret', str(observed))

    def test_disconnect_with_pending_approval_does_not_affect_another_session(self):
        self.transport.close()
        code = r'''import json,os,sys,time
def send(value): print(json.dumps(value),flush=True)
for line in sys.stdin:
 m=json.loads(line); method=m.get('method')
 if method=='initialize': result={'protocolVersion':1,'agentCapabilities':{}}
 elif method=='session/new': result={'sessionId':'fixture-session'}
 elif method=='session/prompt':
  if sys.argv[1]!='healthy':
   send({'id':'approval','method':'session/request_permission','params':{'sessionId':'fixture-session','options':[{'optionId':'allow','name':'Allow','kind':'allow_once'}]}})
   while not os.path.exists(sys.argv[1]): time.sleep(.01)
   os._exit(0)
  result={'stopReason':'end_turn'}
 else: continue
 send({'id':m['id'],'result':result})
'''
        root = Path(self.temp.name)
        marker = root / 'disconnect-now'
        manager = SessionManager()
        self.addCleanup(manager.close)
        def create(argument):
            adapter = KiroSession(sys.executable, root)
            adapter.transport = RustProviderTransport(Path(SERVICE), [sys.executable, '-u', '-c', code, argument], root)
            return adapter
        failed = manager.add('failed', lambda: create(str(marker)), provider='kiro')
        healthy = manager.add('healthy', lambda: create('healthy'), provider='kiro')
        def wait(predicate):
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                if predicate(): return
                time.sleep(.01)
            self.fail('Timed out waiting for session state')
        wait(lambda: failed.status == healthy.status == 'ready')
        for session in (failed, healthy):
            while not session.events.empty(): session.events.get_nowait()
        manager.send('failed', 'request approval')
        wait(lambda: 'approval' in failed.approvals)
        marker.touch()
        wait(lambda: failed.status in {'error', 'disconnected'})
        with failed.lock:
            self.assertFalse(failed.approvals)
        with self.assertRaises(ValueError):
            manager.respond_permission('failed', 'approval', 'allow')
        self.assertEqual(healthy.status, 'ready')
        manager.send('healthy', 'continue independently')
        wait(lambda: healthy.status == 'ready' and not healthy.busy)
        self.assertTrue(any(event.get('type') == 'completed' for event in list(healthy.events.queue)))

    def test_cancel_waits_for_prompt_write_through_both_transports(self):
        self.transport.close()
        code = r'''import json,sys
pending=None; count=0
def send(value): print(json.dumps(value),flush=True)
for line in sys.stdin:
 m=json.loads(line); method=m.get('method')
 if method=='initialize': result={'protocolVersion':1,'agentCapabilities':{}}
 elif method=='session/new': result={'sessionId':'fixture-session'}
 elif method=='session/prompt':
  count+=1
  with open(sys.argv[1],'a') as log: log.write('prompt\n')
  if count==1: pending=m['id']; continue
  result={'stopReason':'end_turn'}
 elif method=='session/cancel':
  with open(sys.argv[1],'a') as log: log.write('cancel\n')
  send({'id':pending,'result':{'stopReason':'cancelled'}}); pending=None; continue
 else: continue
 send({'id':m['id'],'result':result})
'''
        root = Path(self.temp.name)
        for native in (False, True):
            with self.subTest(rust=native):
                log = root / ('rust.log' if native else 'python.log')
                adapter = KiroSession(sys.executable, root)
                argv = [sys.executable, '-u', '-c', code, str(log)]
                adapter.transport = (RustProviderTransport(Path(SERVICE), argv, root) if native
                                     else JsonRpcProcess(argv, root))
                raw = adapter.transport._service if native else adapter.transport
                original_send = raw._send
                entered, release = threading.Event(), threading.Event()
                seen_cancel = threading.Event()
                def delayed_send(message):
                    method = message.get('method')
                    inner = message.get('params', {}).get('method') if native else method
                    if inner == 'session/prompt' and not entered.is_set():
                        entered.set()
                        if not release.wait(5): raise TransportError('test prompt write timed out')
                    if inner == 'session/cancel': seen_cancel.set()
                    return original_send(message)
                raw._send = delayed_send
                manager = SessionManager()
                try:
                    session = manager.add('test', lambda: adapter, provider='kiro')
                    def wait(predicate):
                        deadline = time.monotonic() + 8
                        while time.monotonic() < deadline:
                            if predicate(): return
                            time.sleep(.01)
                        self.fail('Timed out waiting for ACP session')
                    wait(lambda: session.status == 'ready')
                    while not session.events.empty(): session.events.get_nowait()
                    manager.send('test', 'first')
                    self.assertTrue(entered.wait(2))
                    manager.cancel('test')
                    self.assertFalse(seen_cancel.wait(.1))
                    release.set()
                    wait(lambda: session.status == 'ready' and not session.cancel_in_flight)
                    self.assertTrue(seen_cancel.is_set())
                    while not session.events.empty(): session.events.get_nowait()
                    manager.send('test', 'second')
                    wait(lambda: session.status == 'ready' and not session.busy)
                    self.assertEqual(log.read_text().splitlines(), ['prompt', 'cancel', 'prompt'])
                finally:
                    release.set()
                    manager.close()
