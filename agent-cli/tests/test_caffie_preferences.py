import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from companion_cli.hub import caffie_preferences as prefs
from companion_cli.hub.agent_setup import AgentSetup
from companion_cli.hub.terminal import Hub
from companion_cli.hub.manager import Session


class CaffiePreferencesTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name)
        self.store_patch = patch.object(prefs, 'preferences_path', return_value=self.path / 'caffie.json')
        self.store_patch.start()

    def tearDown(self):
        self.store_patch.stop()
        self.directory.cleanup()

    def test_saved_provider_skips_picker_and_override_wins_without_launch(self):
        prefs.save('OpenCode')
        hub = Hub(self.path)
        try:
            with patch('companion_cli.hub.terminal.load_providers', return_value={'opencode': object(), 'codex': object()}), \
                 patch('companion_cli.hub.agent_setup.load_providers', return_value={'opencode': object(), 'codex': object()}), \
                 patch.object(hub, 'add') as add:
                self.assertTrue(hub.submit('/coffi'), hub.notice)
                self.assertEqual(hub._agent_setup.provider, 'opencode')
                self.assertEqual(hub._agent_setup.stage, 'review')
                self.assertTrue(hub.submit('/setup cancel'))
                self.assertTrue(hub.submit('/caffie codex'))
                self.assertEqual(hub._agent_setup.provider, 'codex')
                self.assertEqual(prefs.load(), 'opencode')
                add.assert_not_called()
        finally:
            hub.close()

    def test_missing_or_corrupt_preference_falls_back_and_forget_clears(self):
        hub = Hub(self.path)
        try:
            with patch('companion_cli.hub.terminal.load_providers', return_value={}), \
                 patch('companion_cli.hub.agent_setup.load_providers', return_value={}):
                prefs.save('removed')
                self.assertTrue(hub.submit('/caffie'))
                self.assertEqual(hub._agent_setup.stage, 'provider')
                hub.submit('/setup cancel')
                (self.path / 'caffie.json').write_text('broken')
                self.assertTrue(hub.submit('/caffie'))
                self.assertEqual(hub._agent_setup.stage, 'provider')
                hub.submit('/setup cancel')
                self.assertTrue(hub.submit('/caffie forget'))
                self.assertIsNone(prefs.load())
        finally:
            hub.close()

    def test_only_accepted_caffie_setup_is_saved_and_write_failure_is_not_a_resend(self):
        session = object()
        hub = SimpleNamespace(manager=SimpleNamespace(sessions={'Caffie': session}), active=lambda: 'Caffie',
                              submit=Mock(return_value=False), notice='sent', _agent_setup=None)
        setup = AgentSetup(provider='opencode', name='Caffie', stage='work', context='Teach clearly', session=session, preset_template='caffie')
        self.assertFalse(setup.handle(hub, 'Hello', None))
        self.assertIsNone(prefs.load())
        hub.submit.return_value = True
        self.assertTrue(setup.handle(hub, 'Hello', None))
        self.assertEqual(prefs.load(), 'opencode')
        hub.submit.reset_mock()
        with patch.object(prefs, 'save', side_effect=OSError('denied')):
            self.assertTrue(setup.handle(hub, 'Next', None))
        hub.submit.assert_called_once_with('Teach clearly\n\nNext')
        self.assertIn('could not be saved', hub.notice)

    def test_live_caffie_is_selected_without_starting_a_provider(self):
        hub = Hub(self.path)
        try:
            hub.manager.sessions['Caffie'] = Session('Caffie', SimpleNamespace(), 'kiro', status='ready')
            with patch.object(hub, 'select_session') as select, patch.object(hub, 'add') as add:
                self.assertTrue(hub.submit('/caffie'))
                select.assert_called_once_with(0)
                add.assert_not_called()
                self.assertIsNone(hub._agent_setup)
        finally:
            hub.manager.sessions.clear()
            hub.close()
