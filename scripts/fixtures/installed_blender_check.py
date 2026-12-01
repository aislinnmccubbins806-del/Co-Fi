"""Disposable installed-hub Blender creation check; no models or network."""
import json
from pathlib import Path
import sys
import time

from companion_cli.hub.terminal import Hub
from companion_cli.runtime_paths import checkout_root, resource_path


def check(workspace):
    workspace.mkdir()
    bridge = resource_path('scripts/creative/blender_bridge.py')
    if checkout_root() is None:
        assert bridge.is_relative_to(Path(sys.prefix)), 'Bridge is outside installed environment'
    scene = json.loads(resource_path('scripts/creative/blender-scene-example.json').read_text(encoding='utf-8'))
    request = workspace / 'request.json'
    request.write_text(json.dumps({'scene': scene, 'output_dir': 'created'}), encoding='utf-8')
    hub = Hub(workspace)

    def wait(predicate, timeout=45):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            hub.poll()
            if predicate():
                return
            time.sleep(.02)
        raise RuntimeError('Timed out: ' + hub.notice)

    try:
        assert hub.submit('/app new blender artist'), hub.notice
        session = hub.manager.sessions['artist']
        wait(lambda: session.status == 'ready')
        assert Path(session.adapter.bridge_script) == bridge
        assert hub.submit('/app schema blender'), hub.notice
        assert hub.submit('/app task request.json'), hub.notice
        wait(lambda: bool(session.approvals))
        assert not (workspace / 'created').exists(), 'Output created before approval'
        hub.manager.respond_permission('artist', next(iter(session.approvals)), 'deny')
        wait(lambda: session.status == 'ready')
        assert not (workspace / 'created').exists(), 'Denied action produced output'
        # This check authorizes only the fixed bundled scene in this new directory.
        assert hub.submit('/app task request.json'), hub.notice
        wait(lambda: bool(session.approvals))
        hub.manager.respond_permission('artist', next(iter(session.approvals)), 'allow')
        wait(lambda: session.status == 'ready', timeout=90)
        result = json.loads(hub.responses['artist'])
        assert result['exit_code'] == 0 and result['visual_review_required']
        output = workspace / 'created'
        with (output / 'scene.blend').open('rb') as file:
            assert file.read(7) == b'BLENDER'
        with (output / 'render.png').open('rb') as file:
            assert file.read(8) == b'\x89PNG\r\n\x1a\n'
        manifest = json.loads((output / 'manifest.json').read_text(encoding='utf-8'))
        assert manifest['status'] == 'created' and manifest['object_count'] == 2
        print('Installed bridge: denial created nothing; approved scene/render/manifest checks passed. Visual review remains required.')
        print('Artifacts:', output)
    finally:
        hub.close()


if __name__ == '__main__':
    check(Path(sys.argv[1]).resolve())
