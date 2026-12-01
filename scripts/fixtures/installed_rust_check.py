"""Run only in the disposable environment made by verify-clean-cli-install.py."""
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from companion_cli.hub.terminal import Hub
from companion_cli.hub.transport import provider_process
from companion_cli.runtime_paths import native_binary, resource_path, checkout_root


def check(checkout, fixture):
    workspace = checkout / 'native test workspace'
    workspace.mkdir()
    suffix = '.exe' if os.name == 'nt' else ''
    native = native_binary('cofai-command-core').parent
    if checkout_root() is None:
        assert native.is_relative_to(Path(sys.prefix)), 'Wheel is using external native services'
    else:
        assert native == checkout / '.tools/cofai-rust-target/release'
    assert resource_path('scripts/creative/blender_bridge.py').is_file()
    assert json.loads(resource_path('scripts/creative/blender-scene-example.json').read_text(encoding='utf-8'))
    hub = Hub(workspace)
    try:
        assert hub._provider_transport == 'rust', hub._provider_transport
        assert hub._provider_service.resolve() == (native / ('cofai-provider-service' + suffix)).resolve()
        assert hub._command_backend_executable.resolve() == (native / ('cofai-command-core' + suffix)).resolve()
        assert hub.submit('/doctor'), hub.notice
        assert 'Rust command backend file found' in '\n'.join(hub.system_lines)
        assert not hub.manager.sessions, 'Doctor started a provider session'
        # The wheel must use its shipped probes, never project scripts. These
        # commands only queue/read; a host and explicit review are still needed.
        probe_root = resource_path('scripts').parent
        for name in ('probe-kiro-startup.py', 'probe-codex-startup.py'):
            probe = probe_root / 'scripts' / name
            assert probe.is_file()
            result = subprocess.run([sys.executable, '-I', str(probe), '--help'],
                                    capture_output=True, timeout=10, check=True)
            assert b'--report' in result.stdout
        assert hub.submit('/verify host'), hub.notice
        assert str(probe_root).replace("'", "''") in '\n'.join(hub.system_lines)
        if os.name == 'nt':
            # Exercise the installed command against an empty queue. Never
            # approve or run a real provider as part of installation checks.
            assert hub.submit('/verify start'), hub.notice
            review_host = hub._verification_host_process
            review_hosts = [review_host]
            try:
                time.sleep(.5)
                assert review_host.poll() is None, 'Installed review console exited early'
                assert hub.submit('/verify start'), hub.notice
                assert hub._verification_host_process is review_host
                assert 'already started' in '\n'.join(hub.system_lines)
                if checkout_root() is None:
                    other_workspace = checkout / 'other review workspace'
                    other_workspace.mkdir()
                    assert hub.submit('/workspace "' + str(other_workspace) + '"'), hub.notice
                    assert hub.submit('/verify start'), hub.notice
                    other_host = hub._verification_host_process
                    review_hosts.append(other_host)
                    assert other_host is not review_host
                    time.sleep(.5)
                    assert all(item.poll() is None for item in review_hosts)
                    assert hub.submit('/workspace "' + str(workspace) + '"'), hub.notice
                    assert hub.submit('/verify start'), hub.notice
                    assert f'PID {review_host.pid}' in '\n'.join(hub.system_lines)
                    assert len(hub._verification_host_processes) == 2
            finally:
                for owned_host in review_hosts:
                    if owned_host.poll() is None:
                        owned_host.terminate()
                    owned_host.wait(timeout=10)
        assert hub.submit('/verify request kiro-startup'), hub.notice
        queue_root = checkout_root() or workspace
        queued = list((queue_root / '.tools/verification-handoff').iterdir())
        assert len(queued) == 1
        request_id = queued[0].name
        assert not (queued[0] / 'claimed.json').exists()
        assert not (queued[0] / 'report.json').exists()
        assert hub.submit('/verify list'), hub.notice
        assert request_id + ' | kiro-startup | pending' in '\n'.join(hub.system_lines)
        assert hub.submit('/verify status ' + request_id), hub.notice
        assert not hub.manager.sessions, 'Verification UI started a provider'
        assert hub.submit('/role create install-guide caffie'), hub.notice
        deadline = time.monotonic() + 15
        while hub._role_pending is not None and time.monotonic() < deadline:
            hub.poll()
            time.sleep(.02)
        assert hub._role_pending is None, 'Role creation timed out'
        role = hub._get_role_backend(workspace).get_role('install-guide')['role']
        assert role['name'] == 'install-guide' and role['mission']
    finally:
        hub.close()
    # Reopen storage through a fresh native backend to check persistence.
    reopened = Hub(workspace)
    try:
        assert reopened._get_role_backend(workspace).get_role('install-guide')['role'] == role
    finally:
        reopened.close()

    log = workspace / 'protocol.jsonl'
    process = provider_process([sys.executable, str(fixture), str(log)], workspace,
                               transport='rust', rust_service=native / ('cofai-provider-service' + suffix))
    try:
        process.start()
        assert process.request('initialize', {'protocolVersion': 1})['protocolVersion'] == 1
        assert process.request('session/new', {'cwd': str(workspace), 'mcpServers': []})['sessionId'] == 'setup-fixture'
    finally:
        process.close()
    methods = [json.loads(line).get('method') for line in log.read_text(encoding='utf-8').splitlines()]
    assert methods == ['initialize', 'session/new'], methods

    png = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=')
    (workspace / 'preview.png').write_bytes(png)
    result = subprocess.run([str(native / ('cofai-image' + suffix)), str(workspace), 'preview.png'],
                            capture_output=True, timeout=10, check=True)
    image = json.loads(result.stdout)
    assert image['mimeType'] == 'image/png' and base64.b64decode(image['data']) == png
    result = subprocess.run([str(native / ('cofai-image' + suffix)), '--inspect', str(workspace), 'preview.png'],
                            capture_output=True, timeout=10, check=True)
    metadata = json.loads(result.stdout)
    assert 'data' not in metadata
    assert metadata['mimeType'] == 'image/png' and (metadata['width'], metadata['height']) == (1, 1)
    assert metadata['bytes'] == len(png)
    print('Native role persistence, doctor, automatic Rust selection, fixture startup and exact image bytes passed. No model prompt sent.')


if __name__ == '__main__':
    check(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
