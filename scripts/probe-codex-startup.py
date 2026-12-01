"""Bounded installed Codex startup check. Never sends a model prompt."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'agent-cli/src'))
from companion_cli.hub.providers import load_providers, validate_provider
from companion_cli.hub.provider_homes import load_provider_homes, provider_home_environment
from companion_cli.hub.transport import JsonRpcProcess
from companion_cli.hub.windows_profile import windows_profile_lookup


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--provider', default='codex', help='Registered Codex-protocol provider name (default: codex)')
    parser.add_argument('--timeout', type=int, choices=range(5, 121), default=15, metavar='SECONDS')
    parser.add_argument('--report', type=Path, help='Write a new startup-only report; existing files are never replaced')
    args = parser.parse_args()
    if args.report and args.report.exists():
        parser.error('Report already exists; choose a new path')
    provider = load_providers().get(args.provider.casefold())
    if provider is None or provider.protocol != 'codex':
        parser.error('No Codex app-server provider configured')
    validate_provider(provider.name, provider.executable, provider.protocol, provider.args)
    environment = provider_home_environment(provider, load_provider_homes().get(provider.name))
    profile = windows_profile_lookup()[0]
    print('Windows profile lookup:', profile, flush=True)
    print('Cof-Ai home override configured:', bool(environment), flush=True)
    report = {'version': 1, 'check': 'codex_startup', 'provider': provider.name, 'scope': 'local_process',
              'profile_lookup': profile, 'model_prompt_sent': False,
              'steps': [{'name': name, 'status': 'not_run'} for name in
                        ('process_start', 'initialize', 'thread_start', 'cleanup')]}
    transport = JsonRpcProcess([provider.executable, 'app-server', '--listen', 'stdio://'],
                              Path.cwd(), jsonrpc=False, env_overrides=environment)
    step = 0
    try:
        report['steps'][step]['status'] = 'failed'
        transport.start()
        report['steps'][step]['status'] = 'passed'
        step = 1
        report['steps'][step]['status'] = 'failed'
        transport.request('initialize', {'clientInfo': {'name': 'cofai-startup-check', 'version': '1'}}, timeout=args.timeout)
        transport.notify('initialized', {})
        report['steps'][step]['status'] = 'passed'
        step = 2
        report['steps'][step]['status'] = 'failed'
        result = transport.request('thread/start', {'cwd': str(Path.cwd())}, timeout=args.timeout)
        identifier = result.get('thread', {}).get('id') if isinstance(result, dict) else None
        if not isinstance(identifier, str) or not identifier:
            raise ValueError('Invalid thread response')
        report['steps'][step]['status'] = 'passed'
    except Exception as error:
        # Do not include provider text, credentials, paths or session identifiers.
        print(report['steps'][step]['name'] + ': failed (' + type(error).__name__ + ')', flush=True)
    finally:
        try:
            transport.close()
            report['steps'][3]['status'] = 'passed' if transport.process is None or transport.process.poll() is not None else 'failed'
        except Exception:
            report['steps'][3]['status'] = 'failed'
        for item in report['steps']:
            print(item['name'] + ': ' + item['status'], flush=True)
        if args.report:
            with args.report.open('x', encoding='utf-8') as output:
                json.dump(report, output, indent=2)
                output.write('\n')
        print('Startup only: no model access, image interpretation, tools or permissions verified.', flush=True)
    return 0 if all(item['status'] == 'passed' for item in report['steps']) else 1


if __name__ == '__main__':
    raise SystemExit(main())
