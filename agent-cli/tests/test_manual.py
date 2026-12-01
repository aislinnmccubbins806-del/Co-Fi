import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from companion_cli.hub import manual
from companion_cli.hub.agent_setup import AgentSetup
from companion_cli.hub.terminal import Hub


class ManualTests(unittest.TestCase):
    def test_available_without_provider_and_preserves_guided_setup(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            # A user's project cannot replace trusted application documentation.
            (root / 'docs/manual').mkdir(parents=True)
            (root / 'docs/manual/cli-reference.md').write_text('UNTRUSTED-WORKSPACE-MANUAL')
            hub = Hub(root)
            try:
                hub._agent_setup = AgentSetup(stage='context', context='Keep this draft')
                setup = hub._agent_setup
                with patch.object(hub.manager, 'send') as send, patch.object(hub, 'add') as add:
                    self.assertTrue(hub.submit('/manual'), hub.notice)
                    self.assertIn('/manual getting-started', '\n'.join(hub.system_lines))
                    self.assertTrue(hub.submit('/manual cli-reference'), hub.notice)
                    content = '\n'.join(hub.system_lines)
                    self.assertIn('/image', content)
                    self.assertNotIn('UNTRUSTED-WORKSPACE-MANUAL', content)
                    self.assertIs(hub._agent_setup, setup)
                    self.assertEqual(setup.context, 'Keep this draft')
                    send.assert_not_called()
                    add.assert_not_called()
            finally:
                hub.close()

    def test_unknown_paths_rejected_before_resource_access(self):
        with patch.object(manual, 'resource_path') as path:
            for name in ('../secrets', 'C:/secret', 'cli-reference.md', 'missing'):
                with self.assertRaisesRegex(ValueError, 'Unknown manual topic'):
                    manual.read_topic(name)
            path.assert_not_called()

    def test_all_topics_exist_and_reads_are_bounded(self):
        for topic in manual.TOPICS:
            self.assertGreater(len(manual.read_topic(topic)), 100)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'manual.md'
            with patch.object(manual, 'resource_path', return_value=path):
                with self.assertRaisesRegex(ValueError, 'unavailable'):
                    manual.read_topic('cli-reference')
                path.write_bytes(b'x' * (manual.MAX_BYTES + 1))
                with self.assertRaisesRegex(ValueError, 'display limit'):
                    manual.read_topic('cli-reference')
