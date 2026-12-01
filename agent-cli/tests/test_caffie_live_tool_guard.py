"""The opt-in live test must not promote discovery into native actions."""
import importlib.util
from pathlib import Path
import unittest


class LiveToolGuardTests(unittest.TestCase):
    def test_discovery_only_guard_rejects_mutations_and_extra_fields(self):
        path = Path(__file__).resolve().parents[2] / 'scripts/verify-caffie-chat.py'
        spec = importlib.util.spec_from_file_location('cofai_live_tool_test', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual(module.metadata_request('{"tool":"@list","arguments":{}}'), '@list')
        self.assertEqual(module.metadata_request('{"tool":"@describe","arguments":{"name":"doc_new"}}'), '@describe')
        for value in ('{"tool":"doc_new","arguments":{"width":32,"height":32}}',
                      '{"tool":"doc_save","arguments":{"path":"file.pcraft"}}',
                      '{"tool":"@list","arguments":{},"extra":"run"}',
                      '{"tool":"@describe","arguments":{"name":"doc_save"}}',
                      'not JSON', '[]'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                module.metadata_request(value)
