import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from companion_cli.hub.terminal import Hub


@unittest.skipUnless(os.environ.get('COFAI_YOUTUBE_TEST'), 'Opt-in native YouTube local integration (no network)')
class YoutubeHubTests(unittest.TestCase):
    def pump(self, hub, predicate):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            hub.poll()
            if predicate():
                return
            time.sleep(.01)
        self.fail('YouTube helper did not reach expected state: ' + hub.notice)

    def test_offline_preparation_requires_review_and_supports_agent_tools(self):
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory(dir=root / '.tools', prefix='youtube-hub-test-') as directory:
            with patch.dict(os.environ, {'COFAI_YOUTUBE_HOME': str(Path(directory) / 'state')}):
                hub = Hub(Path(directory), command_backend_executable=root / '.tools/cofai-rust-target/release/cofai-command-core.exe')
                try:
                    self.assertTrue(hub.submit('/youtube setup'), hub.notice)
                    self.assertIn('Desktop app', '\n'.join(hub.system_lines))
                    self.assertTrue(hub.submit('/youtube new studio'), hub.notice)
                    session = hub.manager.sessions['studio']
                    self.pump(hub, lambda: session.status == 'ready')
                    self.assertTrue(hub.submit('/youtube status'), hub.notice)
                    self.assertTrue(hub.submit('/youtube doctor'), hub.notice)
                    self.assertTrue(hub.submit('/app describe upload_private'), hub.notice)
                    self.assertTrue(hub.submit('/tool add youtube_tools studio 2 "Use typed YouTube actions with human review"'), hub.notice)
                    fixture = Path(directory) / 'fixture.mp4'
                    fixture.write_bytes(b'Not real media; never uploaded')
                    task = {'tool': 'prepare_upload', 'arguments': {'file': str(fixture), 'title': 'Fixture', 'description': 'Offline only', 'category_id': '22', 'made_for_kids': False, 'contains_synthetic_media': False}}
                    self.assertTrue(hub.submit('/tool call youtube_tools ' + "'" + json.dumps(task) + "'"), hub.notice)
                    self.pump(hub, lambda: bool(session.approvals))
                    identifier, request = next(iter(session.approvals.items()))
                    handle = hub._request_handle('studio', identifier, request)
                    self.assertTrue(hub.submit('/request ' + handle))
                    panel = hub._review_panel
                    panel.key(hub, '\r')
                    self.assertIn(identifier, session.approvals)
                    panel.key(hub, 'P', True)
                    panel.key(hub, '\r')
                    self.pump(hub, lambda: session.status == 'ready' and not hub._tools.calls)
                    result = json.loads(hub.responses['studio'])
                    self.assertFalse(result['result']['network_started'])
                    self.assertEqual(result['result']['prepared']['metadata']['status']['privacyStatus'], 'private')
                    self.assertFalse((Path(directory) / 'state/account.bin').exists())
                    self.assertFalse(hub.submit('/save-session studio'))
                    self.assertTrue(hub.submit('/youtube jobs'))
                finally:
                    hub.close()
