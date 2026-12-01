import tempfile
import unittest
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from companion_cli.hub.manager import Session
from companion_cli.hub.terminal import Hub


class AgentSetupTests(unittest.TestCase):
    def test_caffie_shortcut_uses_guided_template_review_without_creating_role(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            try:
                with patch('companion_cli.hub.caffie_preferences.load', return_value=None), \
                     patch('companion_cli.hub.agent_setup.load_providers', return_value={'opencode': object()}), \
                     patch.object(hub, 'add') as create, patch.object(hub.manager, 'send') as send, \
                     patch.object(hub, '_role_action') as role:
                    self.assertTrue(hub.submit('/caffie'))
                    self.assertEqual(hub._agent_setup.stage, 'provider')
                    self.assertTrue(hub.submit('opencode'))
                    self.assertEqual(hub._agent_setup.name, 'Caffie')
                    self.assertEqual(hub._agent_setup.stage, 'review')
                    self.assertIn('Caffie', hub._agent_setup.context)
                    draft = hub._agent_setup
                    self.assertFalse(hub.submit('/caffie'))
                    self.assertIs(hub._agent_setup, draft)
                    hub.submit('/setup cancel')
                    self.assertTrue(hub.submit('/coffi opencode'))
                    self.assertEqual(hub._agent_setup.stage, 'review')
                    self.assertEqual(hub._agent_setup.context, draft.context)
                    self.assertTrue(hub.submit('/setup context Teach me Rust patiently.'))
                    self.assertEqual(hub._agent_setup.context, 'Teach me Rust patiently.')
                    create.assert_not_called()
                    send.assert_not_called()
                    role.assert_not_called()
            finally:
                hub.close()

    def test_context_session_model_then_work_without_early_send(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            session = Session('helper', SimpleNamespace(close=lambda: None), 'acp', status='starting')
            def add(*args, **kwargs):
                hub.manager.sessions['helper'] = session
                hub.lines['helper'] = deque(maxlen=2000)
                hub.scroll['helper'] = 0
            try:
                with patch('companion_cli.hub.terminal.load_providers', return_value={'opencode': object()}), \
                     patch.object(hub, 'add', side_effect=add) as create, \
                     patch.object(hub.manager, 'send') as send, \
                     patch.object(hub.manager, 'list_models') as models, \
                     patch.object(hub.manager, 'set_model', return_value=True) as model:
                    self.assertTrue(hub.submit('/new agent opencode helper'))
                    self.assertTrue(hub.submit('Review code; explain your evidence.'))
                    create.assert_not_called()
                    send.assert_not_called()
                    self.assertTrue(hub.submit('/setup create'))
                    create.assert_called_once_with('opencode', 'helper')
                    self.assertTrue(hub.submit('too early'))
                    send.assert_not_called()
                    session.status = 'ready'
                    session.events.put({'type': 'ready'})
                    hub.poll()
                    models.assert_called_once_with('helper')
                    session.events.put({'type': 'models', 'result': {'models': [{'id': 'vendor/model'}]}})
                    hub.poll()
                    self.assertEqual(hub._agent_setup.stage, 'model')
                    self.assertTrue(hub.submit('vendor/model'))
                    model.assert_called_once_with('helper', 'vendor/model')
                    send.assert_not_called()
                    self.assertTrue(hub.submit('still too early'))
                    send.assert_not_called()
                    session.events.put({'type': 'model_changed', 'model': 'vendor/model'})
                    hub.poll()
                    self.assertTrue(hub.submit('Review parser.py'))
                    send.assert_called_once_with('helper', 'Review code; explain your evidence.\n\nReview parser.py')
                    self.assertIsNone(hub._agent_setup)
            finally:
                hub.close()

    def test_template_review_cancel_and_unknown_template(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            try:
                with patch('companion_cli.hub.terminal.load_providers', return_value={'opencode': object()}), \
                     patch.object(hub, 'add') as create, patch.object(hub.manager, 'send') as send:
                    hub.submit('/new agent opencode')
                    self.assertFalse(hub.submit('/setup template nonexistent'))
                    self.assertTrue(hub.submit('/setup template caffie'))
                    self.assertIn('Caffie', hub._agent_setup.context)
                    self.assertIn('permissions', hub._agent_setup.context)
                    self.assertEqual(hub._agent_setup.stage, 'review')
                    self.assertFalse(hub.submit('/workspace "somewhere"'))
                    hub.submit('/setup cancel')
                    self.assertIsNone(hub._agent_setup)
                    create.assert_not_called()
                    send.assert_not_called()
            finally:
                hub.close()

    def test_model_errors_do_not_unlock_work_and_other_sessions_cannot_receive_context(self):
        from companion_cli.hub.agent_setup import AgentSetup
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            first = Session('first', SimpleNamespace(close=lambda: None), 'acp', status='ready')
            second = Session('second', SimpleNamespace(close=lambda: None), 'acp', status='ready')
            try:
                for session in (first, second):
                    hub.manager.sessions[session.name] = session
                    hub.lines[session.name] = deque()
                    hub.scroll[session.name] = 0
                setup = AgentSetup('opencode', 'first', 'configuring', 'private context', first)
                hub._agent_setup = setup
                second.events.put({'type': 'model_changed', 'model': 'other'})
                hub.poll()
                self.assertEqual(setup.stage, 'configuring')
                first.events.put({'type': 'model_error', 'message': 'rejected'})
                hub.poll()
                self.assertEqual(setup.stage, 'model')
                hub.submit('/setup default')
                self.assertEqual(setup.stage, 'work')
                hub.selected = 1
                with patch.object(hub.manager, 'send') as send:
                    self.assertFalse(hub.submit('task'))
                    send.assert_not_called()
                hub.selected = 0
                with patch.object(hub.manager, 'send', side_effect=RuntimeError('busy')):
                    self.assertFalse(hub.submit('task'))
                    self.assertIs(hub._agent_setup, setup)
            finally:
                hub.close()

    def test_codex_local_selection_and_provider_choice(self):
        from companion_cli.hub.agent_setup import AgentSetup
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            session = Session('codex', SimpleNamespace(close=lambda: None), 'codex', status='ready')
            try:
                with patch('companion_cli.hub.agent_setup.load_providers', return_value={'codex': object()}):
                    self.assertTrue(hub.submit('/new agent'))
                    self.assertTrue(hub.submit('codex'))
                    self.assertEqual(hub._agent_setup.stage, 'context')
                    self.assertTrue(hub.submit('/setup skip'))
                    self.assertEqual(hub._agent_setup.stage, 'review')
                    hub.submit('/setup cancel')
                hub.manager.sessions['codex'] = session
                hub.lines['codex'] = deque()
                hub.scroll['codex'] = 0
                hub._agent_setup = AgentSetup('codex', 'codex', 'model', '', session)
                with patch.object(hub.manager, 'set_model', return_value=False):
                    self.assertTrue(hub.submit('/setup model example'))
                    self.assertEqual(hub._agent_setup.stage, 'work')
                    self.assertIn('not yet verified', '\n'.join(hub.lines['codex']))
            finally:
                hub.close()
