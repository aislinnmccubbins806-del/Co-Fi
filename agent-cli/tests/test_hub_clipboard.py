import tempfile
import unittest
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from companion_cli.hub.manager import Session
from companion_cli.hub.terminal import Hub


class ClipboardTests(unittest.TestCase):
    def test_copy_selected_display_and_reply_without_sending(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            try:
                for name in ('one', 'two'):
                    hub.manager.sessions[name] = Session(name, SimpleNamespace(close=lambda: None), 'acp', status='ready')
                    hub.lines[name] = deque([name + ' transcript'])
                hub.current_response['one'] = 'live reply'
                hub.responses['one'] = 'old reply'
                with patch('companion_cli.hub.clipboard.copy_text') as copy, patch.object(hub.manager, 'send') as send:
                    self.assertTrue(hub.submit('/copy'))
                    copy.assert_called_with('one transcript')
                    self.assertTrue(hub.submit('/copy reply'))
                    copy.assert_called_with('live reply')
                    hub.selected = 1
                    self.assertTrue(hub.submit('/copy'))
                    copy.assert_called_with('two transcript')
                    send.assert_not_called()
            finally:
                hub.close()

    def test_empty_busy_and_invalid_requests_do_not_claim_success(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            try:
                with patch('companion_cli.hub.clipboard.copy_text', side_effect=OSError('Clipboard busy')) as copy:
                    self.assertFalse(hub.submit('/copy reply'))
                    self.assertFalse(hub.submit('/copy unknown'))
                    copy.assert_not_called()
                    hub.system_lines.append('Setup details')
                    self.assertFalse(hub.submit('/copy'))
                    self.assertIn('Clipboard busy', hub.notice)
            finally:
                hub.close()
