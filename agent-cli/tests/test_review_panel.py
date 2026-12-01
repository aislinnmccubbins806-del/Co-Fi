import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from types import SimpleNamespace

from companion_cli.hub.review_panel import ReviewPanel
from companion_cli.hub.terminal import Hub
from companion_cli.hub.reply_format import style_reply


class ReviewPanelTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.hub = Hub(Path(self.directory.name))
        self.request = {'method': 'session/request_permission', 'params': {'options': [
            {'optionId': 'one-time', 'name': 'Yes, once', 'kind': 'allow_once'},
            {'optionId': 'no', 'name': 'No', 'kind': 'reject_once'}]}}
        self.session = SimpleNamespace(approvals={3: self.request})
        self.hub.manager.sessions['worker'] = self.session
        self.panel = ReviewPanel(self.hub, 'worker', 3, self.request)
        self.hub._review_panel = self.panel

    def tearDown(self):
        self.hub.manager.sessions.clear()
        self.hub.close()
        self.directory.cleanup()

    def test_no_default_and_exact_provider_choice(self):
        self.hub.submit = Mock()
        self.panel.key(self.hub, '\r')
        self.hub.submit.assert_not_called()
        self.panel.key(self.hub, 'P', True)
        self.panel.key(self.hub, 'P', True)
        self.panel.key(self.hub, '\r')
        self.hub.submit.assert_called_once_with('/choose @1 2')

    def test_replaced_request_cannot_be_approved(self):
        self.hub.submit = Mock()
        self.panel.key(self.hub, 'P', True)
        self.session.approvals[3] = dict(self.request)
        self.panel.key(self.hub, '\r')
        self.hub.submit.assert_not_called()
        self.assertIsNone(self.hub._review_panel)

    def test_question_other_requires_final_send(self):
        self.request.update(method='item/tool/requestUserInput', params={'questions': [
            {'id': 'goal', 'question': 'What should I create?', 'options': [{'label': 'Scene'}]}]})
        self.hub.manager.respond_input = Mock()
        self.panel.key(self.hub, 'P', True)
        self.panel.key(self.hub, 'P', True)
        self.panel.key(self.hub, '\r')
        for character in 'A lantern':
            self.panel.key(self.hub, character)
        self.panel.key(self.hub, '\r')
        self.panel.key(self.hub, '\r')
        self.hub.manager.respond_input.assert_not_called()
        self.panel.key(self.hub, 'P', True)
        self.panel.key(self.hub, '\r')
        self.hub.manager.respond_input.assert_called_once_with('worker', 3, {'goal': 'A lantern'}, expected_request=self.request)

    def test_narrow_panel_esc_preserves_composer_and_request(self):
        self.hub.draft = 'unfinished prompt'
        frame = self.panel.render(self.hub, 40, 12)
        self.assertLessEqual(len(frame.splitlines()), 12)
        for line in frame.replace('\x1b[2J\x1b[H', '').splitlines():
            self.assertLessEqual(len(line), 39)
        self.panel.key(self.hub, '\x1b')
        self.assertEqual(self.hub.draft, 'unfinished prompt')
        self.assertIs(self.session.approvals[3], self.request)

    def test_page_down_does_not_skip_review_details_in_short_window(self):
        self.request['params']['details'] = [f'DETAIL-{index:02d}' for index in range(25)]
        seen = ''
        for _ in range(60):
            seen += self.panel.render(self.hub, 40, 12)
            self.panel.key(self.hub, 'Q', True)
        for index in range(25):
            self.assertIn(f'DETAIL-{index:02d}', seen)

    def test_long_other_answer_keeps_typing_end_visible_and_full_answer_for_review(self):
        from companion_cli.hub.display_cells import cells
        self.request.update(method='item/tool/requestUserInput', params={'questions': [
            {'id': 'goal', 'question': 'What should I create?', 'options': []}]})
        self.hub.manager.respond_input = Mock()
        self.panel.key(self.hub, 'P', True)
        self.panel.key(self.hub, '\r')
        answer = 'A detailed workflow ' + '界e\u0301' * 40 + ' END'
        for char in answer:
            self.panel.key(self.hub, char)
        for width, height in ((40, 12), (80, 24)):
            frame = self.panel.render(self.hub, width, height).replace('\x1b[2J\x1b[H', '')
            line = next(line for line in frame.splitlines() if line.startswith('Other > '))
            self.assertIn('~', line)
            self.assertTrue(line.endswith(' END'))
            self.assertLess(cells(line), width)
        self.panel.key(self.hub, '\r')
        self.assertEqual(self.panel.answers, {'goal': answer})
        self.hub.manager.respond_input.assert_not_called()

    def test_formatting_preserves_source_and_code(self):
        for source in ('## Heading', '**bold** and `code`', '> quote', '  print("**literal**")'):
            styled = style_reply(source, code=source.startswith('  '))
            self.assertEqual(re.sub(r'\x1b\[[0-9;]*m', '', styled), source)
