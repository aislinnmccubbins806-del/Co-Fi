"""Probe the configured OpenCode ACP startup without sending a model prompt.

This starts OpenCode and may create a provider-owned session. Provider startup
may use its usual configuration and network access; no model prompt is sent.
"""
from __future__ import annotations

import argparse
import queue
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent-cli" / "src"))

from companion_cli.hub.provider_homes import load_provider_homes, provider_home_environment
from companion_cli.hub.providers import load_providers, validate_provider
from companion_cli.hub.transport import JsonRpcProcess
from companion_cli.storage.store import CompanionError


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=int, choices=range(5, 121), default=30, metavar="SECONDS",
                        help="Wait 5 to 120 seconds for each handshake step (default: 30)")
    options = parser.parse_args()
    try:
        provider = load_providers().get("opencode")
    except (OSError, ValueError, CompanionError) as error:
        print(f"Provider configuration failed: {error}")
        return 1
    if provider is None:
        print("OpenCode is not configured or detected.")
        return 1
    if provider.protocol != "acp":
        print("The configured OpenCode provider does not use ACP.")
        return 1
    try:
        validate_provider(provider.name, provider.executable, provider.protocol, provider.args)
        environment = provider_home_environment(provider, load_provider_homes().get("opencode"))
    except (OSError, ValueError, CompanionError) as error:
        print(f"Provider configuration failed: {error}")
        return 1
    transport = JsonRpcProcess([provider.executable, *provider.args], Path.cwd(), env_overrides=environment)

    def events() -> None:
        while True:
            event = transport.events.get()
            method = event.get("method")
            if method == "cofai/probe_finished":
                return
            if isinstance(method, str) and method.isascii() and len(method) <= 100 and all(c.isalnum() or c in "/_-" for c in method):
                print(f"Provider {'request (not answered)' if 'id' in event else 'notification'}: {method}", flush=True)

    reader = threading.Thread(target=events, daemon=True)
    step = "process start"
    try:
        reader.start()
        transport.start()
        step = "initialize"
        response = transport.request("initialize", {"protocolVersion": 1, "clientCapabilities": {},
            "clientInfo": {"name": "cof-ai", "version": "0.1.0"}}, timeout=options.timeout)
        if not isinstance(response, dict) or response.get("protocolVersion") != 1:
            raise ValueError("Unsupported or invalid ACP protocol version")
        print("Initialize: succeeded (ACP v1).")
        step = "session/new"
        print(f"Waiting up to {options.timeout} seconds for session creation...", flush=True)
        response = transport.request("session/new", {"cwd": str(Path.cwd().resolve()), "mcpServers": []}, timeout=options.timeout)
        if not isinstance(response, dict) or not isinstance(response.get("sessionId"), str) or not response["sessionId"]:
            raise ValueError("Invalid session creation response")
        print("Session creation: succeeded. No model prompt was sent.")
        return 0
    except Exception as error:
        print(f"{step}: failed ({type(error).__name__}).")
        print(f"Detail: {error}")
        return 1
    finally:
        transport.close()
        try:
            transport.events.put({"method": "cofai/probe_finished"}, timeout=1)
        except queue.Full:
            pass
        reader.join(timeout=1)
        if transport.process is not None:
            print(f"Provider process exit code after cleanup: {transport.process.returncode}")


if __name__ == "__main__":
    raise SystemExit(main())
