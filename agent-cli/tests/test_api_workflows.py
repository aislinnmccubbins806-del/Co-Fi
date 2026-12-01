import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from companion_cli.hub.api_workflows import load_workflows, save_workflows, freeai_presets, remove_workflow
from companion_cli.hub.terminal import Hub


class ApiWorkflowTests(unittest.TestCase):
    def test_presets_persist_without_secrets_and_duplicate_preserves_file(self):
        with tempfile.TemporaryDirectory() as directory, patch('companion_cli.hub.api_workflows.app_data_root', return_value=Path(directory)):
            configs = freeai_presets()
            save_workflows(configs)
            self.assertEqual(len(load_workflows()), 5)
            path = Path(directory) / 'hub/api-workflows.json'
            original = path.read_bytes()
            with self.assertRaises(ValueError):
                save_workflows(configs)
            self.assertEqual(path.read_bytes(), original)
            for endpoint in ('http://host/api', 'https://user:pass@host/api', 'https://host/api?key=secret'):
                with self.assertRaises(ValueError):
                    save_workflows([{**configs[0], 'endpoint': endpoint}])
            with self.assertRaises(ValueError):
                save_workflows([{**configs[0], 'key_env': 'sk-free-NOT-A-VARIABLE'}])
            remove_workflow('freeai-video')
            self.assertNotIn('freeai-video', load_workflows())

    def test_preview_is_frozen_send_is_explicit_and_response_is_local(self):
        with tempfile.TemporaryDirectory() as directory, patch('companion_cli.hub.api_workflows.app_data_root', return_value=Path(directory)):
            hub = Hub(Path(directory))
            backend = Mock()
            backend.transport.request.return_value = {'version': 1, 'status': 200, 'body': {'image_url': 'https://example.test/result.png'}}
            try:
                self.assertTrue(hub.submit('/api setup freeai'))
                payload = Path(directory) / 'payload.json'
                payload.write_text(json.dumps({'prompt': 'original'}))
                with patch('companion_cli.hub.api_controller.RustCommandBackend', return_value=backend) as factory:
                    self.assertTrue(hub.submit('/api run freeai-image payload.json'))
                    factory.assert_not_called()
                    self.assertIn('may incur charges', '\n'.join(hub.system_lines))
                    payload.write_text(json.dumps({'prompt': 'changed'}))
                    self.assertFalse(hub.submit('/api run freeai-image payload.json'))
                    self.assertTrue(hub.submit('/api send'))
                    hub._api.worker.join(2)
                    hub.poll()
                    backend.transport.request.assert_called_once()
                    sent = backend.transport.request.call_args.args[1]
                    self.assertEqual(sent['payload'], {'prompt': 'original', 'model': 'sdxl'})
                    self.assertEqual(sent['key_env'], 'FREE_AI_API_KEY')
                    self.assertEqual(sent['origin'], 'user')
                    self.assertIn('result.png', '\n'.join(hub.system_lines))
                    self.assertFalse(hub.submit('/api send'))
            finally:
                hub.close()

    def test_draft_cannot_be_sent_from_another_workspace(self):
        with tempfile.TemporaryDirectory() as directory, patch('companion_cli.hub.api_workflows.app_data_root', return_value=Path(directory)):
            hub = Hub(Path(directory))
            try:
                hub.submit('/api setup freeai')
                payload = Path(directory) / 'payload.json'
                payload.write_text('{"text":"Hello","target":"es"}')
                hub.submit('/api run freeai-translate payload.json')
                original = hub.workspace
                hub.workspace = Path(directory) / 'other'
                with patch('companion_cli.hub.api_controller.RustCommandBackend') as backend:
                    self.assertFalse(hub.submit('/api send'))
                    backend.assert_not_called()
                hub.workspace = original
                self.assertTrue(hub.submit('/api discard'))
            finally:
                hub.close()

    def test_freeai_is_discoverable_as_api_chat(self):
        from companion_cli.hub.providers import load_providers
        with tempfile.TemporaryDirectory() as directory, patch('companion_cli.hub.api_workflows.app_data_root', return_value=Path(directory)):
            save_workflows(freeai_presets())
            providers = load_providers()
            self.assertEqual(providers['freeai'].protocol, 'api')
            self.assertNotIn('freeai-image', providers)

    @unittest.skipUnless(os.environ.get('COFAI_RUST_BACKEND_TEST'), 'Rust backend not configured')
    def test_guided_chat_starts_with_real_rust_validation_without_http(self):
        with tempfile.TemporaryDirectory() as directory, patch('companion_cli.hub.api_workflows.app_data_root', return_value=Path(directory)):
            hub = Hub(Path(directory), command_backend_executable=Path(os.environ['COFAI_RUST_BACKEND_TEST']))
            try:
                self.assertTrue(hub.submit('/api setup freeai'))
                self.assertTrue(hub.submit('/new agent freeai helper'))
                hub.submit('/setup skip')
                self.assertTrue(hub.submit('/setup create'), hub.notice)
                deadline = time.monotonic() + 8
                while time.monotonic() < deadline and hub._agent_setup.stage != 'model':
                    hub.poll()
                    time.sleep(.02)
                self.assertEqual(hub.manager.sessions['helper'].status, 'ready', hub.render())
                self.assertEqual(hub._agent_setup.stage, 'model')
                self.assertIn('Configured model IDs', '\n'.join(hub.lines['helper']))
                self.assertFalse(hub.submit('/save-session'))
                self.assertIn('no remote session', hub.notice)
            finally:
                hub.close()
