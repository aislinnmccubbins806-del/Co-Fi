import os
from pathlib import Path
import unittest
from unittest.mock import patch
from companion_cli.hub.transport import initial_provider_transport, provider_process

class DefaultTransportTests(unittest.TestCase):
    def test_built_native_service_is_preferred_without_launch(self):
        with patch.dict(os.environ, {'COFAI_EXPERIMENTAL_RUST_PROVIDER_SERVICE': ''}), \
             patch.object(Path, 'is_file', return_value=True):
            mode, service = initial_provider_transport()
        self.assertEqual(mode, 'rust')
        self.assertEqual(service.stem, 'cofai-provider-service')

    def test_source_only_install_selects_python(self):
        with patch.dict(os.environ, {'COFAI_EXPERIMENTAL_RUST_PROVIDER_SERVICE': ''}), \
             patch.object(Path, 'is_file', return_value=False):
            self.assertEqual(initial_provider_transport(), ('python', None))

    def test_explicit_invalid_service_is_not_silently_replaced(self):
        with patch.dict(os.environ, {'COFAI_EXPERIMENTAL_RUST_PROVIDER_SERVICE': 'missing-service-for-test.exe'}):
            self.assertEqual(initial_provider_transport(), ('environment', None))
            with self.assertRaises(FileNotFoundError):
                provider_process(['unused'], Path.cwd())
