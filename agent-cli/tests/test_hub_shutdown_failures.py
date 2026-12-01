"""Shutdown failures must not strand later resources or real provider processes."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from companion_cli.hub.terminal import Hub
from companion_cli.hub.manager import Session
from companion_cli.hub.transport import JsonRpcProcess


class HubShutdownTests(unittest.TestCase):
    def test_bridge_failure_still_closes_backend_and_live_provider(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            hub = Hub(root)
            transport = JsonRpcProcess([sys.executable, '-u', '-c', 'import sys; sys.stdin.read()'], root)
            transport.start()
            failure = OSError('bridge close failed')
            hub._tools.bridge = Mock(close=Mock(side_effect=failure))
            backend = hub._tools.backend = Mock()
            hub.manager.sessions['live'] = Session('live', transport, 'acp')
            try:
                with patch.object(hub, '_finish_conversation'):
                    with self.assertRaises(OSError) as caught:
                        hub.close()
                self.assertIs(caught.exception, failure)
                backend.close.assert_called_once_with()
                self.assertIsNotNone(transport.process.poll())
                self.assertFalse(hub.manager.sessions)
            finally:
                transport.close()

    def test_log_failure_still_attempts_every_backend_and_run(self):
        with tempfile.TemporaryDirectory() as folder:
            hub = Hub(Path(folder))
            failure = OSError('log failed')
            hub._conversation_writer = Mock(flush=Mock(side_effect=failure))
            first = Mock(close=Mock(side_effect=RuntimeError('backend failed')))
            second, role, run = Mock(), Mock(), Mock()
            hub._command_backends = {'a': (None, first), 'b': (None, second)}
            hub._role_backend = role
            hub._user_runs['a'] = (None, run)
            with patch.object(hub, '_poll_logs'), patch.object(hub.manager, 'close') as close:
                with self.assertRaises(OSError) as caught:
                    hub.close()
            self.assertIs(caught.exception, failure)
            close.assert_called_once_with()
            hub._conversation_writer.close.assert_called_once_with()
            for resource in (first, second, role, run):
                resource.close.assert_called_once_with()
            self.assertFalse(hub._command_backends)
            self.assertIsNone(hub._role_backend)

    def test_thread_exhaustion_uses_inline_backend_cleanup(self):
        with tempfile.TemporaryDirectory() as folder:
            hub = Hub(Path(folder))
            backend = Mock()
            hub._command_backends['a'] = (None, backend)
            failure = RuntimeError('cannot start thread')
            with patch('companion_cli.hub.terminal.threading.Thread.start', side_effect=failure):
                with self.assertRaises(RuntimeError) as caught:
                    hub.close()
            self.assertIs(caught.exception, failure)
            backend.close.assert_called_once_with()

    def test_api_failure_still_joins_worker_and_closes_manager(self):
        with tempfile.TemporaryDirectory() as folder:
            hub = Hub(Path(folder))
            failure = OSError('api close failed')
            hub._api.backend = Mock(close=Mock(side_effect=failure))
            hub._api.worker = Mock()
            with patch.object(hub.manager, 'close') as close:
                with self.assertRaises(OSError) as caught:
                    hub.close()
            self.assertIs(caught.exception, failure)
            hub._api.worker.join.assert_called_once_with(timeout=2)
            close.assert_called_once_with()
