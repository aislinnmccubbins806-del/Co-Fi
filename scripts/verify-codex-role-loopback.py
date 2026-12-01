"""Verify reviewed role delivery through installed Codex with a local model simulator.

This uses a disposable workspace and dummy credentials. It never contacts the
authenticated model service and does not establish that a real model follows a role.
"""
from __future__ import annotations

import argparse
import importlib.util
import io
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
sys.path.insert(0, str(ROOT / "agent-cli" / "src"))
from companion_cli.hub.providers import Provider
from companion_cli.hub.terminal import Hub


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for child in value:
            yield from strings(child)
    elif isinstance(value, dict):
        for child in value.values():
            yield from strings(child)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex-executable", default=shutil.which("codex"))
    parser.add_argument("--rust-provider-service", help="explicitly test the experimental Rust provider service")
    parser.add_argument("--select-rust-in-cli", action="store_true", help="select the service through /transport")
    args = parser.parse_args()
    if args.select_rust_in_cli and not args.rust_provider_service:
        parser.error("--select-rust-in-cli requires --rust-provider-service")
    if not args.codex_executable or not Path(args.codex_executable).is_file() or Path(args.codex_executable).suffix.lower() in {".cmd", ".bat"}:
        parser.error("Native Codex executable not found; use --codex-executable")
    if os.name != "nt":
        parser.error("The workspace role backend currently requires Windows")
    backend = ROOT / ".tools" / "cofai-rust-target" / "release" / "cofai-command-core.exe"
    if not backend.is_file():
        parser.error("Build the Rust backend with scripts/build-rust-backend.ps1 first")
    spec = importlib.util.spec_from_file_location("cofai_codex_local_simulator", ROOT / "scripts" / "verify-codex-loopback.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("Local simulator unavailable")
    simulator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(simulator)

    class Capture(simulator.ModelSimulator):
        inputs = []
        def do_POST(self):
            size = int(self.headers.get("Content-Length", "0"))
            if size <= 0 or size > 5_000_000:
                self.send_error(400)
                return
            data = self.rfile.read(size)
            body = json.loads(data)
            self.inputs.append(body.get("input", []))
            self.rfile = io.BytesIO(data)
            super().do_POST()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Capture)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with tempfile.TemporaryDirectory(prefix="cofai-codex-role-") as directory:
            workspace = Path(directory)
            config = workspace / "codex-config"
            config.mkdir()
            (config / "config.toml").write_text(
                'model = "gpt-4.1"\nmodel_provider = "cofai_fixture"\napproval_policy = "on-request"\n'
                '[model_providers.cofai_fixture]\nname = "Cof-Ai local test"\n'
                f'base_url = "http://127.0.0.1:{server.server_port}/v1"\n'
                'env_key = "OPENAI_API_KEY"\nwire_api = "responses"\n', encoding="utf-8")
            for key in list(os.environ):
                if any(word in key.upper() for word in ("OPENAI", "CODEX", "OAUTH_TOKEN", "API_KEY", "PROXY", "AWS_", "AZURE_", "GOOGLE_")):
                    os.environ.pop(key, None)
            for key in ("USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA"):
                os.environ[key] = str(workspace)
            if args.rust_provider_service and not args.select_rust_in_cli:
                os.environ["COFAI_EXPERIMENTAL_RUST_PROVIDER_SERVICE"] = str(Path(args.rust_provider_service).resolve(strict=True))
            else:
                os.environ.pop("COFAI_EXPERIMENTAL_RUST_PROVIDER_SERVICE", None)
            os.environ["OPENAI_API_KEY"] = "local-test-key"
            os.environ["NO_PROXY"] = "127.0.0.1,localhost"
            provider = Provider("codex", str(Path(args.codex_executable).resolve()), "codex")
            hub = Hub(workspace, command_backend_executable=backend)
            def wait(predicate, description):
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline:
                    hub.poll()
                    if predicate():
                        return
                    if any(s.status in {"error", "disconnected"} for s in hub.manager.sessions.values()):
                        raise RuntimeError(f"Provider failed during {description}")
                    time.sleep(0.02)
                raise RuntimeError(f"Timed out during {description}: {hub.notice}")
            try:
                with patch("companion_cli.hub.terminal.load_providers", return_value={"codex": provider}), \
                     patch("companion_cli.hub.terminal.load_provider_homes", return_value={"codex": str(config)}):
                    if args.select_rust_in_cli:
                        service_path = Path(args.rust_provider_service).resolve(strict=True)
                        if not hub.submit(f'/transport rust "{service_path}"'):
                            raise RuntimeError(hub.notice)
                    if not hub.submit("/role create scout explorer"):
                        raise RuntimeError(hub.notice)
                    wait(lambda: hub._role_pending is None, "role creation")
                    for field, value in (
                        ('mission', 'COFAI_ROLE_MARKER: explore the assigned files'),
                        ('behavior', 'Investigate carefully and cite evidence'),
                        ('boundaries', 'Stay in the requested area'),
                        ('instructions', 'Report unresolved questions'),
                        ('recommended_mode', 'automatic'),
                    ):
                        if not hub.submit(f'/role set scout {field} "{value}"'):
                            raise RuntimeError(hub.notice)
                        wait(lambda: hub._role_pending is None, f"role editing: {field}")
                    if not hub.submit("/agent new codex reviewer --role scout"):
                        raise RuntimeError(hub.notice)
                    wait(lambda: hub._role_pending is None and hub._role_draft is not None
                         and hub.manager.sessions["reviewer"].status == "ready", "role review")
                    if Capture.calls or Capture.inputs:
                        raise RuntimeError("Provider was prompted before explicit role approval")
                    reviewed = hub._role_draft[3]
                    if hub._role_draft[4] != 'automatic' or not all(value in reviewed for value in (
                            'COFAI_ROLE_MARKER', 'Investigate carefully', 'Stay in the requested area', 'Report unresolved questions')):
                        raise RuntimeError('Role review did not contain the customized fields and recommendation')
                    if not hub.submit('/agent new codex observer'):
                        raise RuntimeError(hub.notice)
                    wait(lambda: hub.manager.sessions['observer'].status == 'ready', 'observer startup')
                    if hub.submit('/role apply'):
                        raise RuntimeError('Role could be applied from the wrong selected session')
                    if Capture.calls or Capture.inputs:
                        raise RuntimeError('A role was sent to another session without explicit selection')
                    if not hub.submit('/agent select reviewer'):
                        raise RuntimeError(hub.notice)
                    if not hub.submit("/role apply"):
                        raise RuntimeError(hub.notice)
                    wait(lambda: hub.manager.sessions["reviewer"].status == "ready"
                         and hub.responses.get("reviewer") == "HELLO", "role delivery")
                    if len(Capture.inputs) != 1 or not any(reviewed in item for item in strings(Capture.inputs[0])):
                        raise RuntimeError("Simulated service did not receive the reviewed role message")
                    command_backend = hub._get_command_backend("reviewer", hub.manager.sessions["reviewer"])
                    if command_backend.permissions("reviewer").get("mode") != "ask":
                        raise RuntimeError("Role application unexpectedly changed command permissions")
                    observer_backend = hub._get_command_backend('observer', hub.manager.sessions['observer'])
                    if observer_backend.permissions('observer').get('mode') != 'ask':
                        raise RuntimeError('Another session command policy changed unexpectedly')
                    # Editing a saved class must not rewrite an already-reviewed snapshot.
                    if not hub.submit('/role prepare scout'):
                        raise RuntimeError(hub.notice)
                    wait(lambda: hub._role_draft is not None and hub._role_pending is None, 'second role staging')
                    staged = hub._role_draft[3]
                    if not hub.submit('/role set scout mission "COFAI_UPDATED_CLASS: review the parser"'):
                        raise RuntimeError(hub.notice)
                    wait(lambda: hub._role_pending is None, 'class update')
                    if hub._role_draft[3] != staged:
                        raise RuntimeError('Saved class edit changed instructions already staged for review')
                    if not hub.submit('/role discard') or not hub.submit('/agent close reviewer'):
                        raise RuntimeError(hub.notice)
                    before_resume = len(Capture.inputs)
                    if not hub.submit('/resume reviewer --role scout'):
                        raise RuntimeError(hub.notice)
                    wait(lambda: hub._role_draft is not None and hub._role_pending is None
                         and hub.manager.sessions['reviewer'].status == 'ready', 'classed session restore')
                    if len(Capture.inputs) != before_resume:
                        raise RuntimeError('Resuming a classed agent sent instructions before approval')
                    if 'COFAI_UPDATED_CLASS' not in hub._role_draft[3]:
                        raise RuntimeError('Restored agent did not stage the updated saved class')
                    if not hub.submit('/role apply'):
                        raise RuntimeError(hub.notice)
                    wait(lambda: hub.manager.sessions['reviewer'].status == 'ready'
                         and len(Capture.inputs) == before_resume + 1, 'updated class delivery')
                    if not any('COFAI_UPDATED_CLASS' in item for item in strings(Capture.inputs[-1])):
                        raise RuntimeError('Updated class instructions did not reach the provider')
                    if hub._get_command_backend('reviewer', hub.manager.sessions['reviewer']).permissions('reviewer').get('mode') != 'ask':
                        raise RuntimeError('Restored class changed permission mode')
                    print("Installed Codex received the explicitly reviewed custom role; the other session received nothing and both permissions remained ask despite an automatic recommendation.")
                    print('Class edits preserved staged snapshots; resume staged the updated class without sending it until explicit apply.')
                    print("The model service was simulated locally; authenticated behavior and role adherence were not tested.")
            finally:
                hub.close()
    finally:
        server.shutdown()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
