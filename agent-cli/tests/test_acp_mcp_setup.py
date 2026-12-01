"""Explicit stdio MCP settings reach ACP setup, never a model prompt."""
import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from companion_cli.hub.kiro import KiroSession
from companion_cli.hub.opencode import OpenCodeSession
from companion_cli.hub.transport import TransportError
from test_hub_kiro import FakeTransport


class AcpMcpSetupTests(unittest.TestCase):
    def config(self, directory):
        return [{'name': 'cofai-agent-tools', 'command': str(Path(directory) / 'mcp.exe'),
                 'args': [], 'env': [{'name': 'COFAI_TOOL_BRIDGE_TOKEN', 'value': 'local-capability'}]}]

    @patch('companion_cli.hub.kiro.provider_process', FakeTransport)
    def test_new_and_load_copy_explicit_settings_for_both_adapters(self):
        with tempfile.TemporaryDirectory() as directory:
            for adapter in (KiroSession, OpenCodeSession):
                for resume in (None, 'saved-session'):
                    with self.subTest(adapter=adapter.__name__, resume=resume):
                        servers = self.config(directory)
                        expected = copy.deepcopy(servers)
                        session = adapter('provider.exe', Path(directory), resume_id=resume, mcp_servers=servers)
                        try:
                            servers[0]['env'][0]['value'] = 'mutated'
                            servers[0]['args'].append('mutated')
                            session.start()
                            method = 'session/load' if resume else 'session/new'
                            params = next(call[1] for call in session.transport.calls if call[0] == method)
                            self.assertEqual(params['mcpServers'], expected)
                            params['mcpServers'][0]['env'][0]['value'] = 'transport-mutated'
                            self.assertEqual(session._mcp_servers, expected)
                            self.assertNotIn('session/prompt', [call[0] for call in session.transport.calls])
                        finally:
                            session.close()

    @patch('companion_cli.hub.kiro.provider_process', FakeTransport)
    def test_default_remains_empty(self):
        with tempfile.TemporaryDirectory() as directory:
            session = KiroSession('provider.exe', Path(directory))
            try:
                session.start()
                params = next(call[1] for call in session.transport.calls if call[0] == 'session/new')
                self.assertEqual(params['mcpServers'], [])
            finally:
                session.close()

    @patch('companion_cli.hub.kiro.provider_process', FakeTransport)
    def test_startup_error_cannot_echo_server_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            session = KiroSession('provider.exe', Path(directory), mcp_servers=self.config(directory))
            with patch.object(session.transport, 'request', side_effect=TransportError('Provider echoed local-capability')):
                with self.assertRaises(TransportError) as caught:
                    session.start()
                self.assertNotIn('local-capability', str(caught.exception))
                self.assertTrue(caught.exception.__suppress_context__)
                self.assertTrue(session.transport.closed)

    def test_invalid_config_rejected_before_provider_construction(self):
        with tempfile.TemporaryDirectory() as directory:
            good = self.config(directory)
            cases = ['not-list', good * 17, good * 2]
            for field, value in [('command', 'relative.exe'), ('command', str(Path(directory) / 'batch.cmd')),
                                 ('args', 'not-list'), ('args', ['x\x00y']), ('env', {'KEY': 'secret'}),
                                 ('env', [{'name': 'KEY', 'value': 3}]),
                                 ('env', [{'name': 'KEY', 'value': 'a'}, {'name': 'key', 'value': 'b'}]),
                                 ('env', [{'name': 'KEY', 'value': 'x' * 8193}])]:
                config = copy.deepcopy(good)
                config[0][field] = value
                cases.append(config)
            with patch('companion_cli.hub.kiro.provider_process') as construct:
                for config in cases:
                    with self.subTest(config_type=type(config).__name__), self.assertRaises(ValueError):
                        KiroSession('provider.exe', Path(directory), mcp_servers=config)
                construct.assert_not_called()
