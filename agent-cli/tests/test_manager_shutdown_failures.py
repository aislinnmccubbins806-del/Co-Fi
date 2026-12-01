"""A failed close must not strand the other live sessions."""
import unittest
import sys
import tempfile
import queue
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from companion_cli.hub.manager import Session, SessionManager
from companion_cli.hub.transport import JsonRpcProcess


class ShutdownFailuresTests(unittest.TestCase):
    def test_request_cleanup_failure_still_closes_all_owned_resources(self):
        manager = SessionManager()
        failure = RuntimeError('request cleanup failed')
        adapter = SimpleNamespace(clear_pending_requests=Mock(side_effect=failure),
                                  close=Mock(side_effect=OSError('provider close also failed')))
        coordinator = SimpleNamespace(close=Mock(side_effect=OSError('coordinator close also failed')))
        session = Session('agent', adapter, 'kiro', status='running', busy=True,
                          terminal_coordinator=coordinator)
        session.approvals[1] = {'method': 'session/request_permission'}
        manager.sessions['agent'] = session
        with self.assertRaises(RuntimeError) as caught:
            manager.close_session('agent')
        self.assertIs(caught.exception, failure)
        self.assertTrue(session.closed.is_set())
        self.assertFalse(session.busy)
        self.assertFalse(session.approvals)
        self.assertFalse(manager.sessions)
        coordinator.close.assert_called_once_with()
        adapter.close.assert_called_once_with()

    def test_worker_start_failure_preserved_when_request_cleanup_also_fails(self):
        manager = SessionManager()
        original = RuntimeError('no worker available')
        adapter = SimpleNamespace(clear_pending_requests=Mock(side_effect=ValueError('clear failed')),
                                  close=Mock())
        with patch('companion_cli.hub.manager.threading.Thread.start', side_effect=original):
            with self.assertRaises(RuntimeError) as caught:
                manager.add('agent', lambda: adapter, 'kiro')
        self.assertIs(caught.exception, original)
        adapter.close.assert_called_once_with()
        self.assertFalse(manager.sessions)

    def test_second_worker_failure_stops_real_event_reader_and_preserves_error(self):
        manager = SessionManager()
        failure = OSError('resource allocation failed')
        inbox = queue.Queue()
        adapter = SimpleNamespace(next_event=lambda timeout: inbox.get(timeout=timeout),
                                  close=Mock(side_effect=RuntimeError('cleanup also failed')))
        started = []
        original_start = threading.Thread.start

        def start(thread):
            if started:
                raise failure
            started.append(thread)
            original_start(thread)

        with patch('companion_cli.hub.manager.threading.Thread.start', new=start):
            with self.assertRaises(OSError) as caught:
                manager.add('exhaustion-check', lambda: adapter, 'kiro')
        started[0].join(timeout=1)
        self.assertFalse(started[0].is_alive())
        self.assertIs(caught.exception, failure)
        self.assertFalse(manager.sessions)
        adapter.close.assert_called_once_with()

    def test_start_thread_exhaustion_does_not_leave_a_ghost_session(self):
        for failed_start in (1, 2):
            with self.subTest(failed_start=failed_start):
                manager = SessionManager()
                adapter = SimpleNamespace(close=Mock())
                coordinator = SimpleNamespace(close=Mock())
                captured = []
                failure = RuntimeError("can't start new thread")
                outcomes = [None] * (failed_start - 1) + [failure]
                with patch('companion_cli.hub.manager.threading.Thread.start', side_effect=outcomes):
                    with self.assertRaises(RuntimeError) as caught:
                        manager.add('agent', lambda: adapter, 'kiro',
                                    terminal_factory=lambda session: coordinator,
                                    on_created=captured.append)
                self.assertIs(caught.exception, failure)
                self.assertFalse(manager.sessions)
                self.assertTrue(captured[0].closed.is_set())
                adapter.close.assert_called_once_with()
                coordinator.close.assert_called_once_with()

    def test_real_provider_process_exits_after_another_session_close_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            transport = JsonRpcProcess([sys.executable, '-u', '-c', 'import sys; sys.stdin.read()'], Path(directory))
            transport.start()
            try:
                manager = SessionManager()
                manager.sessions['broken'] = Session('broken', SimpleNamespace(close=Mock(side_effect=OSError('close failed'))), 'acp')
                manager.sessions['live'] = Session('live', transport, 'acp')
                self.assertIsNone(transport.process.poll())
                with self.assertRaises(OSError):
                    manager.close()
                self.assertIsNotNone(transport.process.poll())
                self.assertFalse(manager.sessions)
            finally:
                transport.close()

    def test_provider_failure_closes_every_session_once_and_reports_original_error(self):
        manager = SessionManager()
        failure = OSError('provider close failed')
        adapters = [SimpleNamespace(close=Mock(side_effect=failure)),
                    SimpleNamespace(close=Mock(side_effect=RuntimeError('second failure'))),
                    SimpleNamespace(close=Mock())]
        sessions = [Session(str(i), adapter, 'acp', status='ready') for i, adapter in enumerate(adapters)]
        manager.sessions.update((session.name, session) for session in sessions)
        with self.assertRaises(OSError) as caught:
            manager.close()
        self.assertIs(caught.exception, failure)
        self.assertFalse(manager.sessions)
        for session in sessions:
            session.adapter.close.assert_called_once_with()
            self.assertTrue(session.closed.is_set())
            self.assertEqual(session.status, 'closed')
        manager.close()
        for adapter in adapters:
            adapter.close.assert_called_once_with()

    def test_coordinator_failure_still_closes_its_adapter_and_next_session(self):
        manager = SessionManager()
        failure = RuntimeError('coordinator close failed')
        coordinator = SimpleNamespace(close=Mock(side_effect=failure))
        first = Session('one', SimpleNamespace(close=Mock()), 'acp', status='ready')
        first.terminal_coordinator = coordinator
        second = Session('two', SimpleNamespace(close=Mock()), 'acp', status='ready')
        manager.sessions.update(one=first, two=second)
        with self.assertRaises(RuntimeError) as caught:
            manager.close()
        self.assertIs(caught.exception, failure)
        coordinator.close.assert_called_once_with()
        first.adapter.close.assert_called_once_with()
        second.adapter.close.assert_called_once_with()
        self.assertFalse(manager.sessions)
