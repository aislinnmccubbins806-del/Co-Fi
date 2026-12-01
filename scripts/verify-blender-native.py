"""Opt-in real Blender sample creation via the Rust command review gate.

--run authorizes this bundled local fixture only. It creates a fresh artifact
directory under .tools, retains outputs/logs, and uses no AI account or network.
"""
import argparse
import json
from pathlib import Path
import shutil
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'agent-cli/src'))
from companion_cli.hub.rust_command_backend import RustCommandBackend


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', action='store_true')
    parser.add_argument('--blender', type=Path, default=Path(r'C:\Program Files\Blender Foundation\Blender 4.2\blender.exe'))
    options = parser.parse_args()
    if not options.run:
        parser.error('Pass --run to authorize this bundled create/render fixture')
    blender = options.blender.resolve(strict=True)
    artifacts = Path(tempfile.mkdtemp(prefix='blender-native-', dir=ROOT / '.tools'))
    source = artifacts / 'input.json'
    shutil.copy2(ROOT / 'scripts/creative/blender-scene-example.json', source)
    backend = RustCommandBackend(ROOT / '.tools/cofai-rust-target/release/cofai-command-core.exe', ROOT)
    try:
        capabilities = backend.start()
        if 1 not in capabilities.get('creative_plan_versions', []):
            raise RuntimeError('Build the Rust backend with creative planning first')
        backend.open_session('blender-smoke')
        plan = backend.transport.request('creative.plan', {
            'app': 'blender', 'operation': 'create_scene', 'executable': str(blender),
            'bridge_script': str(ROOT / 'scripts/creative/blender_bridge.py'),
            'input_file': str(source), 'output_dir': str(artifacts / 'output')})
        (artifacts / 'plan.json').write_text(json.dumps(plan, indent=2), encoding='utf-8')
        proposal = backend.propose_agent('blender-smoke', plan['proposal'])
        if proposal.get('status') != 'pending':
            raise RuntimeError('Expected ask-policy review before execution')
        review = backend.inspect('blender-smoke', proposal['id'])
        if review['argv'] != plan['proposal']['argv']:
            raise RuntimeError('Command changed between plan and review')
        # Explicit --run authorizes precisely the reviewed bundled fixture.
        backend.decide('blender-smoke', proposal['id'], True)
        backend.start_command('blender-smoke', proposal['id'])
        print('Blender fixture started through reviewed Rust command gate.', flush=True)
        deadline = time.monotonic() + 315
        while time.monotonic() < deadline:
            status = backend.command_status('blender-smoke', proposal['id'])
            if status['state'] == 'finished':
                break
            time.sleep(.1)
        else:
            backend.cancel_command('blender-smoke', proposal['id'])
            raise RuntimeError('Blender did not report a terminal outcome in time; cancellation requested, not assumed')
        for stream in ('stdout', 'stderr'):
            offset, chunks = 0, []
            while True:
                chunk = backend.command_output('blender-smoke', proposal['id'], stream, offset, 8192)
                chunks.append(bytes(chunk['bytes']))
                if chunk['next_offset'] == offset:
                    break
                offset = chunk['next_offset']
            (artifacts / f'{stream}.txt').write_bytes(b''.join(chunks))
        (artifacts / 'status.json').write_text(json.dumps(status, indent=2), encoding='utf-8')
        if status.get('outcome') != {'kind': 'exited', 'detail': 0}:
            raise RuntimeError(f'Blender did not complete successfully; inspect {artifacts}')
        output = artifacts / 'output'
        with (output / 'scene.blend').open('rb') as stream:
            if stream.read(7) != b'BLENDER':
                raise RuntimeError('Invalid .blend header')
        with (output / 'render.png').open('rb') as stream:
            if stream.read(8) != b'\x89PNG\r\n\x1a\n':
                raise RuntimeError('Invalid PNG header')
        manifest = json.loads((output / 'manifest.json').read_text(encoding='utf-8'))
        if manifest.get('status') != 'created' or manifest.get('object_count') != 2:
            raise RuntimeError('Unexpected Blender manifest')
        backend.release_command('blender-smoke', proposal['id'])
        print('Observed exit zero, native .blend, rendered PNG and manifest.', flush=True)
        print(f'Artifacts: {output}', flush=True)
    finally:
        backend.close()


if __name__ == '__main__':
    main()
