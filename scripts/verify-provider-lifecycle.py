"""Repeat installed CLI routing/resume or local hub fixture checks; record host resource growth.

Uses only local model simulators; no paid model calls. Does not test all machine
resources or prove absence of leaks. Report paths are explicit and workspace-local.
"""
import argparse
import ctypes
import gc
import importlib.util
import json
import os
from pathlib import Path
import sys
import threading
import time
import tempfile
import shutil
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'agent-cli/src'))


def fixture_cycle(rust_service):
    """Exercise real hub threads/processes with local protocol peers, no accounts."""
    from companion_cli.hub.providers import Provider
    from companion_cli.hub.terminal import Hub
    with tempfile.TemporaryDirectory(prefix='provider-cycle-', dir=ROOT / '.tools') as folder:
        workspace = Path(folder)
        shutil.copy2(ROOT / 'scripts/fixtures/codex_image_preview.py', workspace / 'app-server')
        shutil.copy2(ROOT / 'scripts/fixtures/acp_setup_preview.py', workspace / 'acp.py')
        providers = {
            'codex-fixture': Provider('codex-fixture', sys.executable, 'codex'),
            'acp-fixture': Provider('acp-fixture', sys.executable, 'acp',
                                    ('-u', str(workspace / 'acp.py'), str(workspace / 'acp.jsonl'))),
        }
        with patch.dict(os.environ, {'LOCALAPPDATA': str(workspace / 'appdata'),
                                     'XDG_DATA_HOME': str(workspace / 'data')}), \
             patch('companion_cli.hub.terminal.load_providers', return_value=providers), \
             patch('companion_cli.hub.terminal.load_provider_homes', return_value={}):
            hub = Hub(workspace)
            def submit(command):
                if not hub.submit(command):
                    raise RuntimeError('Fixture command rejected: ' + hub.notice)
            def pump(predicate):
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    hub.poll()
                    if predicate():
                        return
                    if any(s.status in {'error', 'disconnected'} for s in hub.manager.sessions.values()):
                        raise RuntimeError('Fixture session failed during lifecycle check')
                    time.sleep(.01)
                raise RuntimeError('Fixture lifecycle timed out; no retry')
            try:
                submit('/transport rust "' + str(rust_service) + '"' if rust_service else '/transport python')
                submit('/agent new codex-fixture coder')
                submit('/agent new acp-fixture helper')
                pump(lambda: all(s.status == 'ready' for s in hub.manager.sessions.values()))
                for name, marker in [('coder', 'CODEX-IMAGE-FIXTURE-OK'), ('helper', 'SETUP-FIXTURE-OK')]:
                    submit('/agent select ' + name)
                    submit('Local lifecycle fixture')
                    pump(lambda: marker in hub.responses.get(name, '') and hub.manager.sessions[name].status == 'ready')
                    submit('/save-session')
                submit('/agent close coder')
                submit('/agent close helper')
                if hub.manager.sessions:
                    raise RuntimeError('Fixture sessions survived close')
            finally:
                hub.close()


def resources():
    count = None
    if os.name == 'nt':
        from ctypes import wintypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.GetProcessHandleCount.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel.GetProcessHandleCount.restype = wintypes.BOOL
        value = wintypes.DWORD()
        if not kernel.GetProcessHandleCount(kernel.GetCurrentProcess(), ctypes.byref(value)):
            raise ctypes.WinError(ctypes.get_last_error())
        count = value.value
    return {'python_threads': threading.active_count(), 'host_handles': count}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cycles', type=int, choices=range(2, 7), default=3)
    parser.add_argument('--rust-provider-service')
    parser.add_argument('--fixtures', action='store_true', help='Use local protocol fixtures instead of installed Codex/OpenCode; no model service')
    parser.add_argument('--report', type=Path, default=ROOT / '.tools/provider-lifecycle-report.json')
    args = parser.parse_args()
    if args.rust_provider_service:
        service = Path(args.rust_provider_service).resolve(strict=True)
        if not service.is_file():
            parser.error('Rust provider service must be a file')
        args.rust_provider_service = str(service)
    destination = args.report.resolve()
    if not destination.is_relative_to(ROOT):
        parser.error('Report must be inside the project workspace')
    driver = None
    if not args.fixtures:
        spec = importlib.util.spec_from_file_location('cofai_lifecycle_driver', ROOT / 'scripts/verify-codex-opencode-loopback.py')
        driver = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(driver)
    report = {'scope': ('Hub with local Codex/ACP protocol fixtures; no installed provider or model access' if args.fixtures else
                        'Installed Codex/OpenCode, local simulated model replies only'),
              'transport': 'rust' if args.rust_provider_service else ('python' if args.fixtures else 'hub_default'),
              'samples': [], 'passed': False}
    try:
        for cycle in range(args.cycles):
            if args.fixtures:
                fixture_cycle(args.rust_provider_service)
            else:
                argv = [str(spec.origin)]
                if args.rust_provider_service:
                    argv += ['--rust-provider-service', args.rust_provider_service]
                with patch.object(sys, 'argv', argv):
                    if driver.main() != 0:
                        raise RuntimeError('Provider interaction check failed')
            gc.collect()
            time.sleep(.5)
            sample = {'cycle': cycle + 1, **resources()}
            report['samples'].append(sample)
            print(json.dumps(sample), flush=True)
        first, last = report['samples'][0], report['samples'][-1]
        # Warm-up is the first completed cycle. Allow small bounded runtime noise.
        if last['python_threads'] > first['python_threads'] + 2:
            raise RuntimeError('Python threads grew across repeated completed lifecycles')
        if first['host_handles'] is not None and last['host_handles'] > first['host_handles'] + 8:
            raise RuntimeError('Host handles grew across repeated completed lifecycles')
        report['passed'] = True
    except Exception as error:
        report['error'] = str(error)
        print('Lifecycle check failed: ' + str(error), flush=True)
    finally:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(report, indent=2), encoding='utf-8')
        print('Report: ' + str(destination), flush=True)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
