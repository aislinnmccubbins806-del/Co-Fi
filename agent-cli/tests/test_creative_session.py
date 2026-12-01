import json
import os
from pathlib import Path
import tempfile
import time
import unittest

from companion_cli.hub.terminal import Hub


@unittest.skipUnless(os.environ.get('COFAI_BLENDER_TEST'), 'Opt-in installed Blender integration')
class CreativeIntegrationTests(unittest.TestCase):
    def pump(self, hub, predicate, seconds=45):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            hub.poll()
            if predicate():
                return
            time.sleep(.02)
        self.fail('Timed out waiting for creative helper: ' + hub.notice)

    def test_review_denial_then_real_creation_through_tool(self):
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory(dir=root / '.tools', prefix='creative-session-test-') as directory:
            hub = Hub(Path(directory), command_backend_executable=root / '.tools/cofai-rust-target/release/cofai-command-core.exe')
            try:
                self.assertTrue(hub.submit('/app new blender artist'), hub.notice)
                session = hub.manager.sessions['artist']
                self.pump(hub, lambda: session.status == 'ready')
                self.assertTrue(hub.submit('/app schema blender'), hub.notice)
                scene = json.loads((root / 'scripts/creative/blender-scene-example.json').read_text())
                task = json.dumps({'scene': scene, 'output_dir': 'created'})
                request_file = Path(directory) / 'request.json'
                request_file.write_text('/quit', encoding='utf-8')
                self.assertFalse(hub.submit('/app task request.json'))
                request_file.write_text(task, encoding='utf-8')
                self.assertTrue(hub.submit('/app task request.json'), hub.notice)
                self.pump(hub, lambda: bool(session.approvals))
                self.assertFalse((Path(directory) / 'created').exists())
                hub.manager.respond_permission('artist', next(iter(session.approvals)), 'deny')
                self.pump(hub, lambda: session.status == 'ready')
                self.assertFalse((Path(directory) / 'created').exists())
                self.assertTrue(hub.submit('/tool add render artist 1 "Create the supplied scene"'), hub.notice)
                # The task must arrive as exact JSON, without a model instruction prefix.
                self.assertTrue(hub.submit('/tool call render ' + "'" + task + "'"), hub.notice)
                self.pump(hub, lambda: bool(session.approvals))
                hub.manager.respond_permission('artist', next(iter(session.approvals)), 'allow')
                self.pump(hub, lambda: (Path(directory) / 'created/render.png').is_file() and session.status == 'ready', seconds=90)
                self.pump(hub, lambda: not hub._tools.calls)
                result = json.loads(hub.responses['artist'])
                self.assertEqual(result['exit_code'], 0)
                self.assertTrue(result['visual_review_required'])
                self.assertFalse(hub.submit('/save-session artist'), hub.notice)
            finally:
                hub.close()
