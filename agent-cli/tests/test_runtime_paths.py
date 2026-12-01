import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from companion_cli import runtime_paths


class RuntimePathsTests(unittest.TestCase):
    def test_checkout_uses_canonical_shared_files_and_built_services(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            package = root / 'agent-cli/src/companion_cli'
            with patch.object(runtime_paths, 'PACKAGE', package):
                self.assertEqual(runtime_paths.checkout_root(), root)
                self.assertEqual(runtime_paths.resource_path('shared/role-templates.json'), root / 'shared/role-templates.json')
                expected = root / '.tools/cofai-rust-target/release' / ('cofai-image.exe' if os.name == 'nt' else 'cofai-image')
                self.assertEqual(runtime_paths.native_binary('cofai-image'), expected)

    def test_installed_package_never_searches_parent_checkout(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            package = root / 'Lib/site-packages/companion_cli'
            with patch.object(runtime_paths, 'PACKAGE', package):
                self.assertIsNone(runtime_paths.checkout_root())
                self.assertEqual(runtime_paths.resource_path('scripts/creative/blender_bridge.py'),
                                 package / '_resources/scripts/creative/blender_bridge.py')
                self.assertEqual(runtime_paths.native_binary('cofai-image').parent, package / '_native')
