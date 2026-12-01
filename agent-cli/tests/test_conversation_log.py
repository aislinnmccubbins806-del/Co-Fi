import hashlib
import os
import queue
import tempfile
import threading
import time
import unittest
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, Mock

from companion_cli.hub.conversation_log import Conversation, ConversationWriter
from companion_cli.hub.manager import Session
from companion_cli.hub.rust_command_backend import RustCommandBackend
from companion_cli.hub.session_store import SessionStore
from companion_cli.hub.terminal import Hub


class ConversationBufferTests(unittest.TestCase):
    def test_worker_start_failure_rejects_work_and_close_remains_safe(self):
        writer = ConversationWriter(Path('unused'))
        failure = RuntimeError('no thread available')
        with patch('companion_cli.hub.conversation_log.threading.Thread.start', side_effect=failure):
            with self.assertRaises(RuntimeError) as caught:
                writer.submit('load', object(), Path('.'), ('codex', 'rejected'))
        self.assertIs(caught.exception, failure)
        self.assertFalse(writer._pending)
        self.assertFalse(writer._order)
        self.assertIsNone(writer._thread)
        self.assertTrue(writer.flush(timeout=0))
        self.assertTrue(writer.close(timeout=0))

    def test_explicit_retry_does_not_replay_rejected_writer_work(self):
        with tempfile.TemporaryDirectory() as directory:
            writer = ConversationWriter(Path('unused'))
            rejected, accepted = object(), object()
            with patch('companion_cli.hub.conversation_log.threading.Thread.start', side_effect=RuntimeError('no thread')):
                with self.assertRaises(RuntimeError):
                    writer.submit('load', rejected, Path(directory), ('codex', 'rejected'))
            backend = Mock()
            backend.start.return_value = {'transcript_versions': [1]}
            backend._call.return_value = {'revision': 0, 'snapshot': None}
            try:
                with patch('companion_cli.hub.conversation_log.RustCommandBackend', return_value=backend):
                    writer.submit('load', accepted, Path(directory), ('codex', 'accepted'))
                    self.assertTrue(writer.flush(timeout=2))
                backend._call.assert_called_once()
                self.assertEqual(backend._call.call_args.args[1]['session_id'], 'accepted')
                action, token, _, error = writer.results.get_nowait()
                self.assertEqual(action, 'load')
                self.assertIs(token, accepted)
                self.assertIsNone(error)
                self.assertTrue(writer.results.empty())
            finally:
                self.assertTrue(writer.close())

    def test_loading_history_preserves_live_display_in_bounded_deque(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            session = Session('one', SimpleNamespace(close=lambda: None), 'kiro', status='ready')
            hub.manager.sessions['one'] = session
            hub.lines['one'] = deque(['[ready]', 'Agent: new live output'], maxlen=4)
            log = hub._conversation('one')
            log.loading = True
            log.token = object()
            hub._conversation_tokens[log.token] = ('one', log)
            events = queue.Queue()
            events.put(('load', log.token, {'snapshot': {'entries': ['old ' + str(i) for i in range(10)], 'truncated': False}}, None))
            hub._conversation_writer = SimpleNamespace(results=events)
            try:
                hub._poll_logs(schedule=False)
                self.assertEqual(list(hub.lines['one'])[-2:], ['[ready]', 'Agent: new live output'])
                self.assertIn('display trimmed', hub.lines['one'][0])
                self.assertIn('old 9', hub.lines['one'][1])
            finally:
                hub._conversation_writer = None
                hub.close()

    def test_multibyte_and_control_expansion_are_bounded(self):
        log = Conversation(None)
        log.append('Agent', '\t\U0001f600' * 200000, stream=True)
        self.assertTrue(log.truncated)
        self.assertLessEqual(log._bytes, 800000)
        self.assertTrue(all(len(entry) <= 8192 for entry in log.entries))
        before = log._bytes
        log.append('Agent', 'tail', stream=True)
        self.assertEqual(log._bytes, sum(log._size(item) for item in log.entries))
        self.assertGreater(log._bytes, 0)


@unittest.skipUnless(os.environ.get('COFAI_RUST_BACKEND_TEST'), 'Rust backend not configured')
class ConversationIntegrationTests(unittest.TestCase):
    def _hub(self, root):
        hub = Hub(root, command_backend_executable=Path(os.environ['COFAI_RUST_BACKEND_TEST']))
        hub.store = SessionStore(root, data_dir=root / 'state')
        session = Session('one', SimpleNamespace(close=lambda: None), 'kiro', status='ready')
        session.session_id = 'flush-session'
        hub.manager.sessions['one'] = session
        hub.session_providers['one'] = 'kiro'
        hub.lines['one'] = deque(maxlen=2000)
        hub.responses['one'] = ''
        hub.current_response['one'] = ''
        hub.scroll['one'] = 0
        return hub

    def _load(self, root):
        backend = RustCommandBackend(Path(os.environ['COFAI_RUST_BACKEND_TEST']), root / 'state')
        try:
            backend.start()
            return backend._call('transcript.load', {'key': hashlib.sha256(b'kiro\0flush-session').hexdigest(),
                                                     'provider': 'kiro', 'session_id': 'flush-session'})['snapshot']
        finally:
            backend.close()

    def test_close_flushes_final_delta_without_waiting_for_debounce(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hub = self._hub(root)
            try:
                hub._append_response('one', 'first')
                self.assertTrue(hub.submit('/save-session'))
                self.assertTrue(hub._conversation_writer.flush())
                hub._poll_logs(schedule=False)
                hub._append_response('one', ' final delta')
                hub.close()
                self.assertIn('Agent: first final delta', self._load(root)['entries'])
                self.assertIsNone(hub._conversation_shutdown_warning)
            finally:
                hub.close()

    def test_close_drains_captured_live_text_without_replaying_or_approving(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hub = self._hub(root)
            try:
                hub._log_message('one', 'You', 'question')
                hub._enable_log('one')
                events = hub.manager.sessions['one'].events
                for i in range(600):
                    events.put({'type': 'provider_event', 'message': {
                        'method': 'item/agentMessage/delta', 'params': {'delta': 'x'}}})
                events.put({'type': 'provider_event', 'message': {'method': 'session/update',
                    'params': {'update': {'sessionUpdate': 'agent_message_chunk', 'content': {'text': 'tail'}}}}})
                events.put({'type': 'provider_event', 'replay': True, 'message': {'method': 'session/update',
                    'params': {'update': {'sessionUpdate': 'agent_message_chunk', 'content': {'text': 'SECRET_HISTORY'}}}}})
                events.put({'type': 'provider_event', 'message': {'id': 1,
                    'method': 'item/agentMessage/delta', 'params': {'delta': 'SECRET_REQUEST'}}})
                hub.close()
                self.assertEqual(self._load(root)['entries'], ['You: question', 'Agent: ' + 'x' * 600 + 'tail'])
            finally:
                hub.close()

    def test_close_finishes_pending_history_load_before_final_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = self._hub(root)
            original._log_message('one', 'You', 'old question')
            original._enable_log('one')
            original.close()
            hub = self._hub(root)
            entered, release, closed = threading.Event(), threading.Event(), threading.Event()
            actual = RustCommandBackend._call
            def delayed(backend, method, params):
                result = actual(backend, method, params)
                if method == 'transcript.load':
                    entered.set()
                    if not release.wait(5):
                        raise RuntimeError('test timeout')
                return result
            closer = None
            try:
                with patch.object(RustCommandBackend, '_call', delayed):
                    hub._enable_log('one', load=True, identity=('kiro', 'flush-session'))
                    self.assertTrue(entered.wait(3))
                    hub._log_message('one', 'You', 'new question while loading')
                    closer = threading.Thread(target=lambda: (hub.close(), closed.set()))
                    closer.start()
                    self.assertFalse(closed.wait(.1))
                    release.set()
                    closer.join(8)
                    self.assertTrue(closed.is_set())
                entries = self._load(root)['entries']
                self.assertIn('You: old question', entries)
                self.assertIn('You: new question while loading', entries)
            finally:
                release.set()
                if closer is not None:
                    closer.join(8)
                hub.close()

    def test_closed_agent_retires_buffer_and_worker_revision(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = self._hub(Path(directory))
            try:
                hub._log_message('one', 'You', 'saved question')
                hub._enable_log('one')
                log = hub._conversations['one']
                token = log.token
                hub.manager.sessions['one'].events.put({'type': 'completed', 'final_text': 'last queued answer'})
                self.assertTrue(hub.submit('/agent close'))
                self.assertEqual(log.entries, [])
                self.assertTrue(hub._conversation_writer.flush())
                hub._poll_logs(schedule=False)
                self.assertNotIn(token, hub._conversation_tokens)
                self.assertNotIn(token, hub._conversation_writer._revisions)
                self.assertNotIn(token, hub._conversation_writer._failed)
                self.assertIn('Agent: last queued answer', self._load(Path(directory))['entries'])
            finally:
                hub.close()

    def test_live_save_resume_and_forget_with_real_rust(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hub = Hub(root, command_backend_executable=Path(os.environ['COFAI_RUST_BACKEND_TEST']))
            hub.store = SessionStore(root, data_dir=root / 'state')
            def add(provider, name, **kwargs):
                session = Session(name, SimpleNamespace(close=lambda: None), 'kiro', status='ready')
                session.session_id = kwargs.get('resume_id', 'provider-session')
                hub.manager.sessions[name] = session
                hub.session_providers[name] = provider
                hub.lines[name] = deque(maxlen=2000)
                hub.responses[name] = ''
                hub.current_response[name] = ''
                hub.scroll[name] = 0
                return session
            def wait(predicate):
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    hub.poll()
                    if predicate():
                        return
                    time.sleep(.02)
                self.fail(hub.notice + '\n' + '\n'.join(hub.system_lines))
            try:
                add('kiro', 'Caffie')
                with patch.object(hub.manager, 'send'):
                    self.assertTrue(hub.submit('remember purple mug'))
                hub._append_response('Caffie', 'Purple ')
                hub._append_response('Caffie', 'mug remembered.')
                hub.lines['Caffie'].append('SECRET_ENV_REVIEW_DO_NOT_LOG')
                self.assertTrue(hub.submit('/save-session'))
                wait(lambda: getattr(hub._conversations['Caffie'], 'announced', False))
                self.assertTrue(hub.submit('/agent close'))
                with patch.object(hub, 'add', side_effect=add), patch.object(hub.manager, 'send') as send:
                    self.assertTrue(hub.submit('/resume caffie'))
                    wait(lambda: not hub._conversations['Caffie'].loading)
                    send.assert_not_called()
                restored = '\n'.join(hub.lines['Caffie'])
                self.assertIn('[LOCAL HISTORY] You: remember purple mug', restored)
                self.assertIn('[LOCAL HISTORY] Agent: Purple mug remembered.', restored)
                self.assertNotIn('SECRET_ENV_REVIEW_DO_NOT_LOG', restored)
                with patch.object(hub.manager, 'send'):
                    self.assertTrue(hub.submit('next question'))
                hub._append_response('Caffie', 'next answer')
                self.assertTrue(hub.submit('/forget-session caffie'))
                wait(lambda: any('Local conversation log removed' in line for line in hub.system_lines))
                hub._append_response('Caffie', 'must not recreate')
                hub.poll()
                self.assertEqual(hub.store.list(), [])
                backend = RustCommandBackend(Path(os.environ['COFAI_RUST_BACKEND_TEST']), root / 'state')
                try:
                    backend.start()
                    key = hashlib.sha256(b'kiro\0provider-session').hexdigest()
                    result = backend._call('transcript.load', {'key': key, 'provider': 'kiro', 'session_id': 'provider-session'})
                    self.assertIsNone(result['snapshot'])
                finally:
                    backend.close()
            finally:
                hub.close()
