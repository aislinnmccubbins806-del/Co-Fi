import json
import os
import sys
import tempfile
import time
import unittest
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from companion_cli.hub.terminal import Hub
from companion_cli.hub.manager import Session
from companion_cli.hub.providers import Provider
from companion_cli.hub.craft_session import CraftSession
from companion_cli.hub.caffie_tools import refresh, guide


@unittest.skipUnless(os.environ.get('COFAI_RUST_BACKEND_TEST'), 'Rust backend required')
class CaffieToolsTests(unittest.TestCase):
    def test_refresh_does_not_regrant_registered_disconnected_helper(self):
        for status in ('disconnected', 'error'):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as directory:
                hub = Hub(Path(directory), command_backend_executable=Path(os.environ['COFAI_RUST_BACKEND_TEST']))
                helper = object.__new__(CraftSession)
                helper.app = 'deckcraft'
                api = Mock()
                hub.manager.sessions['slides'] = Session('slides', helper, 'deckcraft', status='ready')
                hub.manager.sessions['Caffie'] = Session('Caffie', api, 'api', status='ready')
                hub.lines.update(slides=deque(), Caffie=deque())
                try:
                    refresh(hub, 'Caffie')
                    tool, = hub._tools.tools
                    token = hub._tools.identity('Caffie')
                    self.assertIn(tool, hub._tools.grants[token])
                    hub._tools.command('tool', ('revoke', 'Caffie', tool))
                    hub.manager.sessions['slides'].status = status
                    refresh(hub, 'Caffie')
                    self.assertNotIn(tool, hub._tools.grants[token])
                    self.assertEqual(hub._tools.rpc('list', {'parent': token})['tools'], [])
                    self.assertNotIn(tool, guide(hub, 'Caffie'))
                    # Explicit refresh may grant the same registered helper after recovery.
                    hub.manager.sessions['slides'].status = 'ready'
                    refresh(hub, 'Caffie')
                    self.assertIn(tool, hub._tools.grants[token])
                    api.prompt.assert_not_called()
                finally:
                    hub.manager.sessions.clear()
                    hub.close()

    def test_deferred_tools_respect_revocation_closure_and_replacement(self):
        from companion_cli.hub.agent_setup import AgentSetup
        for action in ('revoke', 'close', 'replace'):
            with self.subTest(action=action), tempfile.TemporaryDirectory() as directory:
                hub = Hub(Path(directory), command_backend_executable=Path(os.environ['COFAI_RUST_BACKEND_TEST']))
                hub.manager.sessions['Caffie'] = Session('Caffie', Mock(), 'api', status='ready')
                hub.manager.sessions['helper'] = Session('helper', Mock(), 'kiro', status='ready')
                hub.lines.update(Caffie=deque(), helper=deque())
                try:
                    hub._tools.command('tool', ('add', 'review', 'helper', '2', 'Review'))
                    setup = AgentSetup(provider='freeai', name='Caffie', stage='work', context='Teach me',
                                       session=hub.manager.sessions['Caffie'], preset_template='caffie',
                                       caffie_tool_names=('review',),
                                       caffie_tool_bindings={'review': hub._tools.tools['review']})
                    hub._agent_setup = setup
                    if action == 'revoke':
                        self.assertTrue(hub.submit('/tool revoke Caffie review'), hub.notice)
                    elif action == 'close':
                        self.assertTrue(hub.submit('/agent close helper'), hub.notice)
                        hub.poll()
                    else:
                        hub._tools.command('tool', ('remove', 'review'))
                        hub._tools.command('tool', ('add', 'review', 'helper', '2', 'Different task'))
                    with patch.object(hub.manager, 'send') as send, patch('companion_cli.hub.caffie_preferences.save'):
                        self.assertTrue(hub.submit('Start'), hub.notice)
                        send.assert_called_once()
                    token = hub._tools.identity('Caffie')
                    self.assertEqual(hub._tools.grants.get(token, set()), set())
                finally:
                    hub.close()

    def test_empty_acp_caffie_reports_missing_helpers_and_exact_resume_guidance(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(__file__).resolve().parents[2]
            log = Path(directory) / 'acp.jsonl'
            provider = Provider('fixture', sys.executable, 'acp', ('-u', str(root / 'scripts/fixtures/acp_setup_preview.py'), str(log)))
            hub = Hub(Path(directory), command_backend_executable=Path(os.environ['COFAI_RUST_BACKEND_TEST']))
            try:
                with patch('companion_cli.hub.terminal.load_providers', return_value={'fixture': provider}), \
                     patch('companion_cli.hub.agent_setup.load_providers', return_value={'fixture': provider}):
                    self.assertTrue(hub.submit('/caffie fixture'), hub.notice)
                    self.assertTrue(hub.submit('/setup create'), hub.notice)
                deadline = time.monotonic() + 10
                while hub.manager.sessions['Caffie'].status != 'ready' and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(.01)
                self.assertEqual(hub.manager.sessions['Caffie'].status, 'ready')
                context = guide(hub, 'Caffie')
                self.assertIn('no helper tools were registered', context)
                self.assertNotIn('Manual MCP connection required', context)
                self.assertIn('/resume Caffie', context)
                self.assertIn('/app new photocraft image', context)
                self.assertIn('not all provider-native capabilities', context)
                records = [json.loads(line) for line in log.read_text().splitlines()]
                create = next(r for r in records if r.get('method') == 'session/new')
                self.assertEqual(create['params']['mcpServers'], [])
                self.assertFalse(any(r.get('method') == 'session/prompt' for r in records))
            finally:
                hub.close()

    def test_native_registration_api_grant_revocation_and_stale_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), command_backend_executable=Path(os.environ['COFAI_RUST_BACKEND_TEST']))
            helper = object.__new__(CraftSession)
            helper.app = 'photocraft'
            api = Mock()
            hub.manager.sessions['image'] = Session('image', helper, 'kiro', status='ready')
            hub.manager.sessions['Caffie'] = Session('Caffie', api, 'api', status='ready')
            hub.lines['image'] = deque()
            hub.lines['Caffie'] = deque()
            try:
                refresh(hub, 'Caffie')
                tool = next(iter(hub._tools.tools))
                definitions = api.configure_tools.call_args.args[0]
                self.assertEqual(definitions[0]['function']['name'], tool)
                self.assertIn('@describe', definitions[0]['function']['description'])
                self.assertIn('photocraft', guide(hub, 'Caffie'))
                self.assertIn('human review', guide(hub, 'Caffie'))
                hub.selected = hub.names().index('Caffie')
                with patch.object(hub.manager, 'send') as send:
                    self.assertTrue(hub.submit('What can you help me create?'), hub.notice)
                    self.assertIn('@describe', send.call_args.args[1])
                    self.assertTrue(send.call_args.args[1].endswith('What can you help me create?'))
                self.assertEqual(hub._tools.rpc('list', {'parent': hub._tools.identity('Caffie')})['tools'][0]['name'], tool)
                hub._tools.command('tool', ('revoke', 'Caffie', tool))
                self.assertNotIn(tool, guide(hub, 'Caffie'))
                self.assertEqual(len(hub._tools.tools), 1)
                # A replacement session with the same display name cannot inherit the guide/grants.
                hub.manager.sessions['Caffie'] = Session('Caffie', Mock(), 'api', status='ready')
                self.assertEqual(guide(hub, 'Caffie'), '')
                api.prompt.assert_not_called()
            finally:
                hub.manager.sessions.clear()
                hub.close()

    def test_guided_caffie_attaches_real_acp_bridge_before_any_prompt(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(__file__).resolve().parents[2]
            log = Path(directory) / 'acp.jsonl'
            provider = Provider('fixture', sys.executable, 'acp', ('-u', str(root / 'scripts/fixtures/acp_setup_preview.py'), str(log)))
            hub = Hub(Path(directory), command_backend_executable=Path(os.environ['COFAI_RUST_BACKEND_TEST']))
            helper = object.__new__(CraftSession)
            helper.app = 'photocraft'
            hub.manager.sessions['image'] = Session('image', helper, 'kiro', status='ready')
            hub.lines['image'] = deque()
            try:
                with patch('companion_cli.hub.terminal.load_providers', return_value={'fixture': provider}), \
                     patch('companion_cli.hub.agent_setup.load_providers', return_value={'fixture': provider}):
                    self.assertTrue(hub.submit('/caffie fixture'), hub.notice)
                    self.assertTrue(hub.submit('/setup create'), hub.notice)
                deadline = time.monotonic() + 10
                while hub.manager.sessions['Caffie'].status != 'ready' and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(.01)
                self.assertEqual(hub.manager.sessions['Caffie'].status, 'ready')
                records = [json.loads(line) for line in log.read_text().splitlines()]
                create = next(r for r in records if r.get('method') == 'session/new')
                self.assertEqual(create['params']['mcpServers'][0]['name'], 'cofai-agent-tools')
                self.assertFalse(any(r.get('method') == 'session/prompt' for r in records))
                self.assertIn('@describe', guide(hub, 'Caffie'))
            finally:
                hub.manager.sessions.pop('image', None)
                hub.close()
