"""Diagnose Kiro ACP startup without sending a model prompt.

Run in the user's normal terminal from the project directory. This starts Kiro
and may create a provider-owned session. Review output before sharing it.
"""
from __future__ import annotations

import argparse
import json
import queue
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent-cli" / "src"))

from companion_cli.hub.provider_homes import load_provider_homes, provider_home_environment
from companion_cli.hub.providers import KIRO_DEFAULT_ARGS, load_providers, validate_provider
from companion_cli.hub.transport import JsonRpcProcess
from companion_cli.hub.windows_profile import windows_profile_lookup


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=("v1", "v2", "v3"), help="Temporarily select a built-in Kiro engine")
    parser.add_argument("--timeout", type=int, default=60, choices=range(5, 121), metavar="SECONDS",
                        help="Wait 5 to 120 seconds per handshake step (default: 60)")
    parser.add_argument('--report', type=Path, help='Write a new bounded JSON startup report (no raw diagnostics or session IDs)')
    options = parser.parse_args()
    if options.report and options.report.exists():
        parser.error('Report already exists; choose a new path')
    provider = load_providers().get("kiro")
    if provider is None:
        print("Kiro is not configured or detected.")
        return 1
    if provider.protocol != "acp":
        print("The configured Kiro provider does not use ACP.")
        return 1
    validate_provider(provider.name, provider.executable, provider.protocol, provider.args)
    environment = provider_home_environment(provider, load_provider_homes().get("kiro"))
    print(f"Using automatically detected Kiro: {provider.builtin_kiro}")
    print(f"ACP launch arguments match the built-in default: {provider.args == KIRO_DEFAULT_ARGS}")
    print(f"Cof-Ai home override configured: {bool(environment)}")
    profile_status, profile_hresult = windows_profile_lookup()
    report = {'version': 1, 'check': 'acp_startup', 'provider': 'kiro', 'scope': 'local_process',
              'profile_lookup': profile_status, 'model_prompt_sent': False,
              'steps': [{'name': name, 'status': 'not_run'} for name in
                        ('process_start', 'initialize', 'session_new', 'cleanup')]}
    if profile_status == "unavailable":
        print(f"Windows profile folder lookup: unavailable (0x{profile_hresult:08X}); this may affect Kiro and may not be fixed by KIRO_HOME.")
    elif profile_status == "available":
        print("Windows profile folder lookup: available.")
    if options.engine and not provider.builtin_kiro:
        print("Engine selection is only supported for automatically detected Kiro.")
        return 1
    args = ("acp", "--agent-engine", options.engine) if options.engine else provider.args
    argv = [provider.executable, *args]
    transport = JsonRpcProcess(argv, Path.cwd(), env_overrides=environment)
    def report_events() -> None:
        while True:
            event = transport.events.get()
            method = event.get("method")
            if method == "cofai/probe_finished":
                return
            if method == "cofai/transport_closed":
                diagnostic = event.get("params", {}).get("diagnostic")
                if diagnostic:
                    print(f"Provider diagnostic: {diagnostic}", flush=True)
            elif isinstance(method, str) and method.isascii() and len(method) <= 100 and all(c.isalnum() or c in "/_-" for c in method):
                label = "request (not answered)" if "id" in event else "notification"
                print(f"Provider {label}: {method}", flush=True)

    reader = threading.Thread(target=report_events, daemon=True)
    step = "process start"
    try:
        reader.start()
        transport.start()
        report['steps'][0]['status'] = 'passed'
        step = "initialize"
        report['steps'][1]['status'] = 'failed'
        result = transport.request("initialize", {
            "protocolVersion": 1, "clientCapabilities": {},
            "clientInfo": {"name": "cof-ai", "version": "0.1.0"},
        }, timeout=options.timeout)
        if not isinstance(result, dict) or result.get("protocolVersion") != 1:
            print("Initialize returned an unsupported or invalid protocol version.")
            return 1
        print("Initialize: succeeded (ACP v1).")
        report['steps'][1]['status'] = 'passed'
        step = "session/new"
        report['steps'][2]['status'] = 'failed'
        print(f"Waiting up to {options.timeout} seconds for session creation...", flush=True)
        result = transport.request("session/new", {"cwd": str(Path.cwd().resolve()), "mcpServers": []}, timeout=options.timeout)
        if not isinstance(result, dict) or not isinstance(result.get("sessionId"), str) or not result["sessionId"]:
            print("Session creation returned an invalid result.")
            return 1
        print("Session creation: succeeded. No model prompt was sent.")
        report['steps'][2]['status'] = 'passed'
        return 0
    except Exception as error:
        if step == 'process start':
            report['steps'][0]['status'] = 'failed'
        print(f"{step}: failed ({type(error).__name__}).")
        # The error may include provider-supplied text; users should review it
        # before sharing, as provider diagnostics are not a privacy boundary.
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
        report['steps'][3]['status'] = ('passed' if transport.process is None or transport.process.poll() is not None else 'failed')
        if options.report:
            with options.report.open('x', encoding='utf-8') as output:
                json.dump(report, output, indent=2)
                output.write('\n')
            print('Structured startup report written. It does not verify model access or tools.')


if __name__ == "__main__":
    raise SystemExit(main())
