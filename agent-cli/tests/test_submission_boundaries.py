"""Local bookkeeping cannot turn an accepted provider submission into a retry."""
import tempfile
import queue
import unittest
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from companion_cli.hub.manager import Session, SessionManager
from companion_cli.hub.session_store import SessionStore
from companion_cli.hub.terminal import Hub


class SubmissionBoundaryTests(unittest.TestCase):
    def test_local_failures_after_chat_or_share_keep_submission_accepted(self):
        for provider in ('kiro', 'codex', 'claude', 'api'):
            for command in ('Hello', '/send-share'):
                for failure_point in ('_log_message', '_record_task'):
                    with self.subTest(provider=provider, command=command, failure=failure_point), tempfile.TemporaryDirectory() as directory:
                        hub = Hub(Path(directory))
                        hub.manager.sessions['agent'] = Session('agent', SimpleNamespace(close=lambda: None), provider, status='ready')
                        hub.lines['agent'] = deque()
                        hub.share_draft = ('source', 'agent', 'Reviewed context') if command == '/send-share' else None
                        try:
                            with patch.object(hub.manager, 'send') as send, patch.object(hub, failure_point, side_effect=OSError('local failed')):
                                self.assertTrue(hub.submit(command), hub.notice)
                                self.assertIn('submitted', hub.notice)
                                self.assertIn('local', hub.notice)
                                self.assertIsNone(hub.share_draft)
                                if command == '/send-share':
                                    self.assertFalse(hub.submit('/send-share'))
                                self.assertEqual(send.call_count, 1)
                        finally:
                            hub.close()

    def test_worker_oserror_does_not_leave_unsent_session_running(self):
        manager = SessionManager()
        adapter = SimpleNamespace(prepare_prompt=Mock(), abort_prepared_prompt=Mock(), close=Mock())
        session = Session('agent', adapter, 'kiro', status='ready')
        manager.sessions['agent'] = session
        with patch('companion_cli.hub.manager.threading.Thread.start', side_effect=OSError('allocation failed')):
            with self.assertRaises(OSError):
                manager.send('agent', 'Hello')
        self.assertFalse(session.busy)
        self.assertEqual(session.status, 'ready')
        adapter.abort_prepared_prompt.assert_called_once_with()
        manager.close()

    def test_resume_log_failure_does_not_claim_provider_start_failed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hub = Hub(root)
            hub.store = SessionStore(root, data_dir=root / 'metadata')
            hub.store.save('agent', 'kiro', 'saved-id')
            def add(*args, **kwargs):
                hub.manager.sessions['agent'] = Session('agent', SimpleNamespace(close=lambda: None), 'kiro', status='starting')
                hub.lines['agent'] = deque()
            try:
                with patch.object(hub, 'add', side_effect=add) as start, patch.object(hub, '_enable_log', side_effect=OSError('log failed')):
                    self.assertTrue(hub.submit('/resume agent'), hub.notice)
                    self.assertIn('local history', hub.notice)
                    self.assertIn('started', hub.notice)
                    start.assert_called_once()
            finally:
                hub.close()

    def test_failed_history_queue_does_not_leave_loading_or_auto_save_enabled(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            hub.manager.sessions['agent'] = Session('agent', SimpleNamespace(close=lambda: None), 'kiro', status='ready')
            writer = Mock()
            writer.results = queue.Queue()
            writer.submit.side_effect = OSError('worker unavailable')
            hub._conversation_writer = writer
            try:
                with self.assertRaises(OSError):
                    hub._enable_log('agent', load=True, identity=('kiro', 'saved-id'))
                log = hub._conversations['agent']
                self.assertFalse(log.loading)
                self.assertIsNone(log.token)
                self.assertEqual(hub._conversation_tokens, {})
            finally:
                hub.close()
