"""Opt-in check of installed Codex and Claude with isolated local simulators."""
from __future__ import annotations

import argparse
import importlib.util
import os
import shutil
import sys
import tempfile
import threading
import time
from collections import deque
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent-cli" / "src"))
from companion_cli.hub.claude import ClaudeSession
from companion_cli.hub.codex import CodexSession
from companion_cli.hub.terminal import Hub


def load_simulator(filename: str, name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / filename)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load {filename}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.ModelSimulator


def wait_for(hub: Hub, predicate, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while True:
        hub.poll()
        if predicate():
            return
        if any(session.status in {"error", "disconnected"} for session in hub.manager.sessions.values()):
            raise RuntimeError("A provider session failed; inspect the isolated test output")
        if time.monotonic() >= deadline:
            raise RuntimeError("Timed out waiting for the provider sessions")
        time.sleep(0.05)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex-executable", default=shutil.which("codex"))
    default_claude = Path(os.environ.get("USERPROFILE", "")) / ".local" / "bin" / "claude.exe"
    parser.add_argument("--claude-executable", default=str(default_claude))
    args = parser.parse_args()
    for value in (args.codex_executable, args.claude_executable):
        if not value or not Path(value).is_file() or Path(value).suffix.lower() in {".cmd", ".bat"}:
            parser.error("Both native executables must exist; specify their paths if necessary")
    codex_exe, claude_exe = str(Path(args.codex_executable).resolve()), str(Path(args.claude_executable).resolve())
    codex_sim = load_simulator("verify-codex-loopback.py", "cofai_codex_simulator")
    claude_sim = load_simulator("verify-claude-loopback.py", "cofai_claude_simulator")
    # The Claude simulator's first two responses request tools. Start at its
    # text response for this routing check; no tool use is needed here.
    claude_sim.calls = 2
    servers = [ThreadingHTTPServer(("127.0.0.1", 0), handler) for handler in (codex_sim, claude_sim)]
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with tempfile.TemporaryDirectory(prefix="cofai-multiagent-verify-") as directory:
            root = Path(directory)
            config = root / "codex-config"
            config.mkdir()
            (config / "config.toml").write_text(
                'model = "gpt-4.1"\nmodel_provider = "cofai_fixture"\n'
                '[model_providers.cofai_fixture]\nname = "Cof-Ai local test"\n'
                f'base_url = "http://127.0.0.1:{servers[0].server_port}/v1"\n'
                'env_key = "OPENAI_API_KEY"\nwire_api = "responses"\n', encoding="utf-8")
            for key in list(os.environ):
                if any(word in key.upper() for word in ("OPENAI", "CODEX", "CLAUDE_CODE", "ANTHROPIC", "OAUTH_TOKEN", "API_KEY", "PROXY", "AWS_", "AZURE_", "GOOGLE_")):
                    os.environ.pop(key, None)
            for key in ("USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA"):
                os.environ[key] = str(root)
            common = {"NO_PROXY": "127.0.0.1,localhost"}
            codex = CodexSession(codex_exe, root, model="gpt-4.1", env_overrides={
                **common, "CODEX_HOME": str(config), "OPENAI_API_KEY": "local-test-key"})
            claude = ClaudeSession(claude_exe, root, model="sonnet", env_overrides={
                **common, "CLAUDE_CONFIG_DIR": str(root / "claude-config"), "ANTHROPIC_API_KEY": "local-test-key",
                "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{servers[1].server_port}",
                "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"})
            claude.transport.argv.insert(1, "--bare")
            hub = Hub(root)
            try:
                for name, adapter in (("codex", codex), ("claude", claude)):
                    hub.lines[name] = deque(maxlen=2000)
                    hub.responses[name] = ""
                    hub.current_response[name] = ""
                    hub.scroll[name] = 0
                    hub.manager.add(name, lambda adapter=adapter: adapter, name)
                wait_for(hub, lambda: all(session.status == "ready" for session in hub.manager.sessions.values()))
                hub.selected = 0
                if not hub.submit("FIRST_USER_MARKER"):
                    raise RuntimeError(hub.notice)
                hub.selected = 1
                if not hub.submit("SECOND_USER_MARKER"):
                    raise RuntimeError(hub.notice)
                wait_for(hub, lambda: bool(hub.responses["codex"]) and bool(hub.responses["claude"]))
                if (hub.responses != {"codex": "HELLO", "claude": "Finished."}
                        or codex_sim.contexts[0][2] or claude_sim.contexts[0][0]):
                    raise RuntimeError("Initial responses or session isolation did not match")
                previous_calls = claude_sim.calls
                if not hub.submit("/share codex") or hub.share_draft != ("codex", "claude", "HELLO"):
                    raise RuntimeError("Could not stage the selected response")
                if claude_sim.calls != previous_calls:
                    raise RuntimeError("Staging sent a request before confirmation")
                if not hub.submit("/send-share"):
                    raise RuntimeError(hub.notice)
                wait_for(hub, lambda: hub.manager.sessions["claude"].status == "ready")
                if claude_sim.calls != previous_calls + 1 or not claude_sim.shared_codex_context[-1]:
                    raise RuntimeError("The reviewed response did not reach the selected session")
                print("Codex and Claude received separate prompts and returned separate responses.")
                print("A reviewed Codex response reached Claude only after explicit /send-share.")
                print("Both models were simulated locally; authenticated services were not tested.")
            finally:
                hub.manager.close()
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
