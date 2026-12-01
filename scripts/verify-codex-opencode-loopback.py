"""Verify mixed Codex/OpenCode routing with isolated local model simulators.

This developer check starts the installed CLIs in a disposable workspace with
dummy credentials. It does not contact an authenticated model service or prove
that real models follow instructions. No provider tool calls are requested.
"""
from __future__ import annotations

import argparse
import io
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'agent-cli/src'))
from companion_cli.hub.providers import Provider, find_opencode_executable
from companion_cli.hub.terminal import Hub


def load_simulator(name: str, script: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / script)
    if spec is None or spec.loader is None:
        raise RuntimeError('Could not load local simulator')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--codex-executable', default=shutil.which('codex'))
    parser.add_argument('--opencode-executable', default=find_opencode_executable())
    parser.add_argument('--rust-provider-service', help='select the experimental Rust provider service')
    args = parser.parse_args()
    executables = []
    for name, value in (('Codex', args.codex_executable), ('OpenCode', args.opencode_executable)):
        path = Path(value).resolve() if value else None
        if path is None or not path.is_file() or path.suffix.lower() in {'.bat', '.cmd'}:
            parser.error(f'{name} native executable not found; specify its executable path')
        executables.append(str(path))
    rust_service = Path(args.rust_provider_service).resolve(strict=True) if args.rust_provider_service else None
    if rust_service is not None and not rust_service.is_file():
        parser.error('Rust provider service must be a file')

    codex_sim = load_simulator('cofai_codex_simulator', 'verify-codex-loopback.py')
    opencode_sim = load_simulator('cofai_opencode_simulator', 'verify-opencode-loopback.py')
    class CapturingCodex(codex_sim.ModelSimulator):
        calls = 0
        contexts = []
        inputs = []

        def do_POST(self) -> None:
            size = int(self.headers.get('Content-Length', '0'))
            if 0 < size <= 5_000_000:
                raw = self.rfile.read(size)
                self.rfile = io.BytesIO(raw)
                self.inputs.append(json.dumps(json.loads(raw).get('input', [])))
            super().do_POST()

    opencode_sim.Simulator.calls = []
    servers = [ThreadingHTTPServer(('127.0.0.1', 0), cls)
               for cls in (CapturingCodex, opencode_sim.Simulator)]
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with tempfile.TemporaryDirectory(prefix='cofai-codex-opencode-') as directory:
            workspace = Path(directory)
            profile, codex_home = workspace / 'profile', workspace / 'codex-config'
            profile.mkdir()
            codex_home.mkdir()
            (codex_home / 'config.toml').write_text(
                'model = "gpt-4.1"\nmodel_provider = "cofai_fixture"\napproval_policy = "on-request"\n'
                '[model_providers.cofai_fixture]\nname = "Cof-Ai local test"\n'
                f'base_url = "http://127.0.0.1:{servers[0].server_port}/v1"\n'
                'env_key = "OPENAI_API_KEY"\nwire_api = "responses"\n', encoding='utf-8')
            config = {'model': 'cofai/cofai-fixture', 'providers': {'cofai': {
                'name': 'Cof-Ai local simulator', 'env': ['COFAI_FIXTURE_KEY'],
                'package': '@opencode/ai/providers/openai-compatible',
                'settings': {'baseURL': f'http://127.0.0.1:{servers[1].server_port}/v1'},
                'models': {'cofai-fixture': {'name': 'Local fixture'}}}}}
            (workspace / 'opencode.json').write_text(json.dumps(config), encoding='utf-8')
            env = {key: value for key, value in os.environ.items() if key.upper() in {
                'PATH', 'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'PATHEXT', 'TEMP', 'TMP', 'PROCESSOR_ARCHITECTURE'}}
            env.update({'HOME': str(profile), 'USERPROFILE': str(profile), 'APPDATA': str(profile / 'appdata'),
                        'LOCALAPPDATA': str(profile / 'localappdata'), 'XDG_CONFIG_HOME': str(profile / 'config'),
                        'XDG_DATA_HOME': str(profile / 'data'), 'XDG_CACHE_HOME': str(profile / 'cache'),
                        'OPENAI_API_KEY': 'local-test-key', 'COFAI_FIXTURE_KEY': 'local-only-test',
                        'NO_PROXY': '127.0.0.1,localhost'})
            providers = {'codex': Provider('codex', executables[0], 'codex'),
                         'opencode': Provider('opencode', executables[1], 'acp', ('acp',), builtin_opencode=True)}
            with patch.dict(os.environ, env, clear=True), \
                 patch('companion_cli.hub.terminal.load_providers', return_value=providers), \
                 patch('companion_cli.hub.terminal.load_provider_homes', return_value={'codex': str(codex_home)}):
                hub = Hub(workspace)
                def submit(command: str) -> None:
                    if not hub.submit(command):
                        raise RuntimeError(f'{command}: {hub.notice}')
                def wait(predicate, description: str) -> None:
                    deadline = time.monotonic() + 30
                    while time.monotonic() < deadline:
                        hub.poll()
                        if predicate():
                            return
                        if any(session.status in {'error', 'disconnected'} for session in hub.manager.sessions.values()):
                            raise RuntimeError(f'Provider failed during {description}; inspect local hub diagnostics')
                        time.sleep(.05)
                    raise RuntimeError(f'Timed out during {description}: {hub.notice}')
                try:
                    if rust_service is not None:
                        submit(f'/transport rust "{rust_service}"')
                    submit('/New Agent codex coder')
                    submit('/setup skip')
                    submit('/setup create')
                    wait(lambda: hub.manager.sessions['coder'].status == 'ready', 'Codex startup')
                    wait(lambda: hub._agent_setup.stage == 'model', 'Codex model discovery')
                    submit('/setup default')
                    submit('FIRST_USER_MARKER')
                    wait(lambda: hub.manager.sessions['coder'].status == 'ready' and hub.responses.get('coder') == 'HELLO', 'Codex turn')
                    submit('/agent new opencode explorer')
                    wait(lambda: hub.manager.sessions['explorer'].status == 'ready', 'OpenCode startup')
                    submit('SECOND_USER_MARKER')
                    wait(lambda: hub.manager.sessions['explorer'].status == 'ready' and
                         hub.responses.get('explorer') == 'HELLO_FROM_TWO', 'OpenCode turn')
                    initial = [json.dumps(body) for body in opencode_sim.Simulator.calls]
                    if not initial or any('FIRST_USER_MARKER' in body or 'Context explicitly shared' in body for body in initial):
                        raise RuntimeError('Unexpected context in initial OpenCode turn')
                    if (not CapturingCodex.contexts or not CapturingCodex.contexts[0][0]
                            or any(second for _, _, second in CapturingCodex.contexts)):
                        raise RuntimeError('Unexpected context in Codex turn')
                    codex_calls = len(CapturingCodex.contexts)
                    submit('/share CODER')
                    if hub.share_draft != ('coder', 'explorer', 'HELLO'):
                        raise RuntimeError('Staged share did not match the reviewed response')
                    time.sleep(.25)  # Observe briefly for a delayed, unintended request.
                    hub.poll()
                    if (len(opencode_sim.Simulator.calls) != len(initial)
                            or len(CapturingCodex.contexts) != codex_calls):
                        raise RuntimeError('Staging the share sent a model request')
                    submit('/send-share')
                    wait(lambda: hub.manager.sessions['explorer'].status == 'ready' and
                         any('SECOND_USER_MARKER' in json.dumps(body) and 'Context explicitly shared' in json.dumps(body)
                             and 'HELLO' in json.dumps(body)
                             for body in opencode_sim.Simulator.calls), 'explicit share')
                    if len(CapturingCodex.contexts) != codex_calls:
                        raise RuntimeError('The source session unexpectedly received another turn')
                    opencode_calls = len(opencode_sim.Simulator.calls)
                    submit('/agent select coder')
                    submit('/share EXPLORER')
                    if hub.share_draft != ('explorer', 'coder', 'HELLO_FROM_TWO'):
                        raise RuntimeError('Reverse share did not match the reviewed response')
                    time.sleep(.25)
                    hub.poll()
                    if len(CapturingCodex.inputs) != codex_calls or len(opencode_sim.Simulator.calls) != opencode_calls:
                        raise RuntimeError('Staging the reverse share sent a model request')
                    submit('/send-share')
                    wait(lambda: hub.manager.sessions['coder'].status == 'ready' and
                         any('Context explicitly shared from session explorer' in body and 'HELLO_FROM_TWO' in body
                             for body in CapturingCodex.inputs[codex_calls:]), 'reverse explicit share')
                    if (len(opencode_sim.Simulator.calls) != opencode_calls or
                            any('SECOND_USER_MARKER' in body for body in CapturingCodex.inputs)):
                        raise RuntimeError('Reverse sharing changed the source or exposed its prompt')
                    for name, expected in (('coder', 'HELLO'), ('explorer', 'HELLO_FROM_TWO')):
                        saved_id = hub.manager.sessions[name].session_id
                        submit(f'/agent close {name}')
                        submit(f'/resume {name}')
                        wait(lambda: hub.manager.sessions[name].status == 'ready', name + ' resume')
                        if hub.manager.sessions[name].session_id != saved_id:
                            raise RuntimeError('Resume changed the provider conversation identity')
                        submit('CONTINUE_TEST_MARKER')
                        wait(lambda: hub.manager.sessions[name].status == 'ready' and
                             hub.responses.get(name) == expected, name + ' resumed turn')
                    print('Installed Codex and OpenCode kept initial prompts separate; reviewed shares reached each destination after explicit send.')
                    print('Both completed sessions were closed, resumed by saved name, and answered another turn with the same provider session ID.')
                    print('Local simulators and dummy credentials were used; authenticated services and tmux were not tested.')
                finally:
                    hub.close()
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
