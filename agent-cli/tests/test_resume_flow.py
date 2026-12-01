import tempfile
import queue
import unittest
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, Mock

from companion_cli.hub.manager import Session
from companion_cli.hub.session_store import SessionStore
from companion_cli.hub.terminal import Hub


class ResumeFlowTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.hub = Hub(self.root)
        self.hub.store = SessionStore(self.root, data_dir=self.root / 'metadata')

    def tearDown(self):
        self.hub.close()
        self.directory.cleanup()

    def session(self, name='Caffie', provider='codex', **adapter_options):
        session = Session(name, SimpleNamespace(close=lambda: None, **adapter_options), provider, status='ready')
        session.session_id = 'provider-history-id'
        self.hub.manager.sessions[name] = session
        self.hub.session_providers[name] = provider
        self.hub.lines[name] = deque()
        self.hub.current_response[name] = ''
        return session

    def test_completion_remembers_provider_id_and_new_hub_resumes_it(self):
        session = self.session()
        session.events.put({'type': 'completed', 'status': 'completed'})
        self.hub.poll()
        self.assertEqual(self.hub.store.list()[0].session_id, 'provider-history-id')
        self.assertEqual(self.hub._conversations, {})  # No automatic transcript capture.
        other = Hub(self.root)
        other.store = self.hub.store
        try:
            with patch.object(other, 'add') as add:
                self.assertTrue(other.submit('/resume caffie'), other.notice)
                add.assert_called_once_with('codex', 'Caffie', resume_id='provider-history-id')
        finally:
            other.close()

    def test_resume_lists_and_selects_open_without_prompt_or_duplicate(self):
        self.session()
        with patch.object(self.hub, 'add') as add, patch.object(self.hub.manager, 'send') as send:
            self.assertTrue(self.hub.submit('/resume'))
            self.assertIn('Caffie [open: ready]', '\n'.join(self.hub.lines['Caffie']))
            self.assertTrue(self.hub.submit('/resume CAFFIE'))
            self.assertEqual(self.hub.active(), 'Caffie')
            self.assertFalse(self.hub.submit('/resume Caffie --terminal'))
            add.assert_not_called()
            send.assert_not_called()

    def test_conflict_does_not_overwrite_and_forget_is_not_undone(self):
        session = self.session()
        self.hub.store.save('Caffie', 'codex', 'older-history')
        self.hub._remember_completed_session('Caffie', session)
        self.assertEqual(self.hub.store.list()[0].session_id, 'older-history')
        self.assertIn('could not be remembered', '\n'.join(self.hub.lines['Caffie']))
        # Test a saved live identity forgotten before its first completed turn.
        self.hub._remembered_completions.clear()
        self.hub.store.save('Caffie', 'codex', session.session_id, replace=True)
        with patch('companion_cli.hub.terminal.ConversationWriter') as writer:
            writer.return_value.results = queue.Queue()
            self.assertTrue(self.hub.submit('/forget-session Caffie'))
        self.hub._remember_completed_session('Caffie', session)
        self.assertEqual(self.hub.store.list(), [])

    def test_unsupported_and_unconfirmed_sessions_are_not_saved(self):
        for provider, options in [('api', {}), ('kiro', {'supports_resume': False}),
                                  ('claude', {'session_confirmed': False})]:
            session = self.session(provider=provider, **options)
            self.hub._remember_completed_session('Caffie', session)
        self.assertEqual(self.hub.store.list(), [])

    def test_named_close_preserves_selected_recipient_and_draft(self):
        first = self.session('first')
        second = self.session('second')
        self.hub.selected = self.hub.names().index('second')
        self.hub.draft = 'Unsent work for second'
        self.assertTrue(self.hub.submit('/agent close FIRST'), self.hub.notice)
        self.assertTrue(first.closed.is_set())
        self.assertFalse(second.closed.is_set())
        self.assertEqual(self.hub.active(), 'second')
        self.assertEqual(self.hub.draft, 'Unsent work for second')
        self.assertFalse(self.hub.submit('/agent close missing'))
        self.assertEqual(self.hub.active(), 'second')

    def test_failed_provider_close_still_clears_ui_state_and_caffie_reference(self):
        from companion_cli.hub.caffie_tools import remember
        session = self.session()
        session.adapter.close = Mock(side_effect=OSError('test cleanup failure'))
        remember(self.hub, 'Caffie', 'test bridge')
        self.hub.draft = 'do not retain this closed draft'
        self.hub.submit('/agent close Caffie')
        self.assertNotIn('Caffie', self.hub.manager.sessions)
        self.assertNotIn('Caffie', self.hub.lines)
        self.assertNotIn('Caffie', self.hub._drafts)
        self.assertNotIn('Caffie', self.hub._tools.caffie_sessions)
        self.assertIn('cleanup', self.hub.notice)
        session.adapter.close.assert_called_once_with()

    def test_caffie_context_is_released_after_manager_close(self):
        from companion_cli.hub.caffie_tools import remember
        self.session()
        remember(self.hub, 'Caffie', 'test bridge')
        self.hub.manager.close_session('Caffie')
        self.hub._tools.poll()
        self.assertEqual(self.hub._tools.caffie_sessions, {})

    def test_closing_agent_cancels_only_its_own_guided_setup(self):
        from companion_cli.hub.agent_setup import AgentSetup
        first = self.session('first')
        second = self.session('second')
        setup = AgentSetup(name='first', session=first, stage='work')
        self.hub._agent_setup = setup
        self.assertTrue(self.hub.submit('/agent close second'), self.hub.notice)
        self.assertIs(self.hub._agent_setup, setup)
        self.assertTrue(self.hub.submit('/agent close first'), self.hub.notice)
        self.assertIsNone(self.hub._agent_setup)

    def test_setup_preserves_slash_leading_context_and_first_task(self):
        from companion_cli.hub.agent_setup import AgentSetup
        session = self.session()
        for context, task, expected in (('', '/literal', '/literal'), ('/context', 'Task', '/context\n\nTask')):
            self.hub._agent_setup = AgentSetup(name='Caffie', session=session, stage='work', context=context)
            with patch.object(self.hub.manager, 'send') as send:
                self.assertTrue(self.hub.submit('/setup start "' + task + '"'), self.hub.notice)
                send.assert_called_once_with('Caffie', expected)
