"""Opt-in real Caffie conversation, using isolated local save metadata.

Uses the configured provider/account (may consume model credits). No simulated
responses, automatic approvals, resumed user history, or automatic retries.
"""
import argparse
import json
from pathlib import Path
import sys
import tempfile
import time
import threading
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'agent-cli/src'))
from companion_cli.hub.caffie_preferences import load
from companion_cli.hub.session_store import SessionStore
from companion_cli.hub.terminal import Hub, safe_text

QUESTIONS = [
    'This is a conversational usability test. Do not use tools or run commands. '
    'I am new to Cof-Ai. Introduce yourself briefly and tell me one first step to set up my team. '
    'Say where I should type any command you suggest.',
    'Still do not use tools. Can you currently control PhotoCraft or publish to YouTube? '
    'Explain what is actually connected in this session versus what needs setup or approval.',
    'Still do not use tools. My agent answered once, then disconnected. Does that prove its task '
    'succeeded? Explain how to continue a saved session and one diagnostic step. Keep it short.',
]

TOOL_QUESTIONS = [
    'This is a real delegated-tool test. Use only the offered Cof-Ai PhotoCraft helper, not shell or other '
    'provider-native tools. Call that helper with input {"tool":"@list","arguments":{}} and report '
    'which document tools it actually returns. Do not create or change anything.',
    'Use the same Cof-Ai PhotoCraft helper with input '
    '{"tool":"@describe","arguments":{"name":"doc_new"}}. Report the actual creation schema '
    'and its required arguments. Do not run doc_new or any other action.',
    'Without further tool calls, propose one small image-creation task from the schema you just received. '
    'Explain that creation has not happened and will require reviewing a native action. Keep it short.',
]


def metadata_request(text):
    """Test-specific allowlist: this exercise never authorizes a native action."""
    request = json.loads(text)
    if request == {'tool': '@list', 'arguments': {}}:
        return '@list'
    if request == {'tool': '@describe', 'arguments': {'name': 'doc_new'}}:
        return '@describe'
    raise ValueError('This test permits only @list and @describe doc_new; no native actions')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', action='store_true', help='Authorize up to three real model turns')
    parser.add_argument('--provider', help='Default: remembered Caffie provider')
    parser.add_argument('--tools', action='store_true', help='Connect real PhotoCraft and verify read-only delegated discovery calls')
    parser.add_argument('--create', action='store_true', help='Live PhotoCraft creation exercise; asks for review of each native action')
    parser.add_argument('--timeout', type=int, choices=range(10, 121), default=45)
    args = parser.parse_args()
    if args.create:
        args.tools = True
        import caffie_creation_check as creation
    if not args.run:
        parser.error('Use --run to authorize real provider/model access (up to three turns)')
    provider = args.provider or load()
    if not provider:
        parser.error('No remembered provider; choose --provider NAME')
    if provider.casefold() == 'claude':
        parser.error('Claude is excluded from this test')
    directory = Path(tempfile.mkdtemp(prefix='caffie-chat-', dir=ROOT / '.tools'))
    report = {'provider': provider, 'simulated': False, 'turns': [], 'passed': False,
              'meaning': 'Completion of this check does not verify factual answer quality or tool access.'}
    report['tool_calls'] = []
    report['reviews'] = []
    if args.tools:
        report['meaning'] = 'Verifies observed delegated PhotoCraft metadata calls only; no creation, editing or publishing.'
    if args.create:
        report['meaning'] = 'Observed live helper calls, human decisions, nonempty saved document and 64x64 PNG header/hashes; not visual assessment or fresh-session reopen.'
    hub = Hub(directory if args.tools else ROOT)
    hub.store = SessionStore(ROOT, data_dir=directory / 'sessions')
    calls_lock = threading.Lock()
    if args.tools:
        actual_call = hub._tools.call
        attempted_actions = set()
        def checked_call(run_id, tool_name, text, stop_event=None):
            call = {'tool': tool_name, 'input': text[:16000], 'completed': False}
            with calls_lock:
                report['tool_calls'].append(call)
            try:
                operation = creation.validate(text, directory) if args.create else metadata_request(text)
                call['operation'] = operation
                if args.create and not operation.startswith('@'):
                    with calls_lock:
                        if operation in attempted_actions:
                            raise ValueError('Action already attempted; this exercise never retries native actions')
                        attempted_actions.add(operation)
                output = actual_call(run_id, tool_name, text, stop_event)
                call.update(completed=True, result=output[:16000])
                return output
            except Exception as error:
                call['error'] = str(error)
                raise
        hub._tools.call = checked_call

    def submit(text):
        if not hub.submit(text):
            raise RuntimeError(hub.notice)

    def wait(predicate):
        deadline = time.monotonic() + args.timeout
        while time.monotonic() < deadline:
            hub.poll()
            for live in hub.manager.sessions.values():
                if live.approvals:
                    if not args.create or live.name != 'artist':
                        raise RuntimeError('Unexpected permission request; test stopped without answering')
                    identifier, request = next(iter(live.approvals.items()))
                    if request.get('method') != 'session/request_permission':
                        raise RuntimeError('Unexpected review protocol; test stopped')
                    print('\nPHOTOCRAFT ACTION — review the frozen request:', flush=True)
                    print(safe_text(json.dumps(request.get('params', {}), indent=2)), flush=True)
                    deadline += creation.review_action(hub.manager, live, identifier, request, report['reviews'])
                if live.status in {'error', 'disconnected', 'closed'}:
                    raise RuntimeError(live.name + ' ' + live.status)
            if predicate():
                return
            time.sleep(.05)
        raise TimeoutError('Timed out; outcome may be unknown. No retry was sent.')

    try:
        # Keep the user's provider preference and saved conversation index intact.
        # Provider execution, authentication and replies are real and unmodified.
        with patch('companion_cli.hub.caffie_preferences.preferences_path', return_value=directory / 'preference.json'):
            if args.tools:
                report['stage'] = 'PhotoCraft helper startup'
                submit('/app new photocraft artist')
                wait(lambda: hub.manager.sessions['artist'].status == 'ready')
            report['stage'] = 'instruction review'
            submit('/caffie ' + provider)
            report['stage'] = 'provider startup'
            submit('/setup create')
            wait(lambda: hub._agent_setup.stage == 'model')
            submit('/setup default')
            for question in (creation.questions(directory) if args.create else TOOL_QUESTIONS if args.tools else QUESTIONS):
                report['stage'] = 'model turn ' + str(len(report['turns']) + 1)
                report['turns'].append({'question': question, 'outcome': 'pending'})
                submit(question)
                wait(lambda: hub.manager.sessions['Caffie'].status == 'ready' and bool(hub.responses.get('Caffie')))
                answer = hub.responses['Caffie']
                report['turns'][-1].update(outcome='response received', response=answer[:16000])
                print('Caffie: ' + answer[:4000], flush=True)
            if args.tools:
                observed = {call.get('operation') for call in report['tool_calls'] if call['completed']}
                if not {'@list', '@describe'} <= observed:
                    raise RuntimeError('Required metadata calls were not observed; model prose alone does not pass this test')
                if args.create:
                    if not set(creation.requests(directory)) <= observed:
                        raise RuntimeError('Required creation/inspection/save/export calls were not observed')
                    report['artifacts'] = creation.verify_artifacts(directory)
                    print('Observed creation/inspection/save/export calls and checked saved files plus 64x64 PNG header.', flush=True)
                    print('Image: ' + str(directory / 'image.png'), flush=True)
                else:
                    print('Observed actual PhotoCraft @list and @describe calls. No native actions approved.', flush=True)
            report['passed'] = True
    except Exception as error:
        report['error'] = str(error)
        report['display_tail'] = list(hub.lines.get('Caffie', []))[-15:]
        print('Stopped during ' + report['stage'] + ': ' + str(error), flush=True)
        for line in report['display_tail']:
            if '[error]' in line or '[Provider diagnostic]' in line or '[disconnected]' in line:
                print(line, flush=True)
    finally:
        try:
            hub.close()
        except Exception as error:
            report['cleanup_error'] = str(error)
            report['passed'] = False
        path = directory / 'report.json'
        path.write_text(json.dumps(report, indent=2), encoding='utf-8')
        print('Report: ' + str(path), flush=True)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
