import tempfile
import unittest
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from companion_cli.hub.manager import Session
from companion_cli.hub.terminal import Hub


class NewAgentModelsTests(unittest.TestCase):
    def test_alias_discovers_once_after_ready_without_prompt_and_selects_model(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            adapter = SimpleNamespace(close=lambda: None, send=Mock())
            session = Session('opencode', adapter, 'acp', status='starting')
            def add(*args, **kwargs):
                hub.manager.sessions['opencode'] = session
                hub.lines['opencode'] = deque(maxlen=2000)
                hub.scroll['opencode'] = 0
            try:
                with patch.object(hub, 'add', side_effect=add), patch.object(hub.manager, 'list_models') as discover:
                    hub.submit('/agent new opencode')
                    hub.poll()
                    discover.assert_not_called()
                    session.status = 'ready'
                    hub.poll()
                    hub.poll()
                    discover.assert_called_once_with('opencode')
                session.events.put({'type': 'models', 'result': {'source': 'startup', 'current': 'vendor/a',
                    'models': [{'id': 'vendor/a', 'name': 'Model A'}, {'id': 'vendor/b', 'name': 'Model B'}]}})
                hub.poll()
                output = '\n'.join(hub.lines['opencode'])
                self.assertIn('Model B | ID: vendor/b', output)
                self.assertIn('/model MODEL_ID', output)
                with patch.object(hub.manager, 'set_model', return_value=True) as select:
                    hub.submit('/model vendor/b')
                    select.assert_called_once_with('opencode', 'vendor/b')
                adapter.send.assert_not_called()
            finally:
                hub.close()

    def test_failed_or_replaced_session_never_discovers(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            try:
                old = Session('worker', SimpleNamespace(close=lambda: None), 'acp', status='ready')
                hub._new_agent_models['worker'] = old
                with patch.object(hub.manager, 'list_models') as discover:
                    hub.poll()
                    discover.assert_not_called()
                self.assertFalse(hub._new_agent_models)
            finally:
                hub.close()

    def test_explicit_model_skips_discovery(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            try:
                with patch.object(hub, 'add') as add:
                    hub.submit('/agent new opencode --model vendor/a')
                    add.assert_called_once_with('opencode', 'opencode', model='vendor/a')
                self.assertFalse(hub._new_agent_models)
            finally:
                hub.close()
