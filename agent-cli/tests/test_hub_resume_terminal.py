"""Resume opt-in ACP callbacks through the real backend and a local fixture."""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from companion_cli.hub.providers import Provider
from companion_cli.hub.session_store import SessionStore
from companion_cli.hub.terminal import Hub


FIXTURE = r'''import json,pathlib,sys
marker, trace, python = sys.argv[1:]
prompt_id = terminal_id = None
def send(message):
    print(json.dumps({'jsonrpc':'2.0', **message}), flush=True)
for line in sys.stdin:
    message=json.loads(line)
    method=message.get('method')
    if method in ('initialize','session/new','session/load','session/prompt'):
        with open(trace,'a',encoding='utf-8') as stream:
            stream.write(method+'\n')
    if method=='initialize':
        assert message['params']['clientCapabilities'].get('terminal') is True
        send({'id':message['id'],'result':{'protocolVersion':1,'agentCapabilities':{'loadSession':True}}})
    elif method=='session/new':
        send({'id':message['id'],'result':{'sessionId':'saved-session'}})
    elif method=='session/load':
        assert message['params']['sessionId']=='saved-session'
        send({'id':message['id'],'result':{}})
    elif method=='session/prompt':
        prompt_id=message['id']
        program="import pathlib,sys; pathlib.Path(sys.argv[1]).write_text('ran'); print('resumed command output')"
        send({'id':'create','method':'terminal/create','params':{'sessionId':'saved-session','command':python,'args':['-c',program,marker]}})
    elif message.get('id')=='create':
        assert 'error' not in message, message
        terminal_id=message['result']['terminalId']
        send({'id':'wait','method':'terminal/wait_for_exit','params':{'sessionId':'saved-session','terminalId':terminal_id}})
    elif message.get('id')=='wait':
        assert message['result']['exitCode']==0
        send({'id':'output','method':'terminal/output','params':{'sessionId':'saved-session','terminalId':terminal_id}})
    elif message.get('id')=='output':
        assert 'error' not in message, message
        text=message['result']['output']
        send({'method':'session/update','params':{'sessionId':'saved-session','update':{'sessionUpdate':'agent_message_chunk','content':{'type':'text','text':text}}}})
        send({'id':'release','method':'terminal/release','params':{'sessionId':'saved-session','terminalId':terminal_id}})
    elif message.get('id')=='release':
        assert 'error' not in message, message
        send({'id':prompt_id,'result':{'stopReason':'end_turn'}})
'''


@unittest.skipUnless(os.name == 'nt' and os.environ.get('COFAI_RUST_BACKEND_TEST'),
                     'Windows Rust backend executable not configured')
class HubResumeTerminalTests(unittest.TestCase):
    def test_explicit_terminal_resume_resets_policy_and_does_not_send_prompt(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture, marker, trace = root / 'fixture.py', root / 'marker', root / 'trace'
            fixture.write_text(FIXTURE, encoding='utf-8')
            provider = Provider('fixture', sys.executable, 'acp',
                                (str(fixture), str(marker), str(trace), sys.executable))
            hub = Hub(root, command_backend_executable=Path(os.environ['COFAI_RUST_BACKEND_TEST']))
            hub.store = SessionStore(root, data_dir=root / 'metadata')

            def wait_for(predicate):
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    hub.poll()
                    if predicate():
                        return
                    session = hub.manager.sessions.get('engineer')
                    if session is not None and session.status in {'error', 'disconnected'}:
                        self.fail(f"Provider failed: {list(hub.lines.get('engineer', []))}")
                    time.sleep(.02)
                self.fail(f"Timed out: {list(hub.lines.get('engineer', []))}")

            try:
                with patch('companion_cli.hub.terminal.load_providers', return_value={'fixture': provider}), \
                     patch('companion_cli.hub.terminal.load_provider_homes', return_value={}):
                    self.assertTrue(hub.submit('/role create reviewer reviewer'), hub.notice)
                    wait_for(lambda: hub._role_pending is None)
                    self.assertTrue(hub.submit('/agent new fixture engineer --terminal'), hub.notice)
                    wait_for(lambda: hub.manager.sessions['engineer'].status == 'ready')
                    self.assertTrue(hub.submit('/agent permissions automatic'), hub.notice)
                    wait_for(lambda: 'engineer' not in hub._command_pending)
                    self.assertEqual(hub._get_command_backend('engineer', hub.manager.sessions['engineer']).permissions('engineer')['mode'], 'automatic')
                    self.assertTrue(hub.submit('/save-session'), hub.notice)
                    self.assertTrue(hub.submit('/agent close'), hub.notice)
                    self.assertTrue(hub.submit('/resume engineer --terminal --role reviewer'), hub.notice)
                    wait_for(lambda: 'engineer' in hub.manager.sessions and hub.manager.sessions['engineer'].status == 'ready'
                             and hub._role_pending is None and hub._role_draft is not None)
                    self.assertEqual(hub.manager.sessions['engineer'].session_id, 'saved-session')
                    self.assertIn('Role: Reviewer', str(hub.lines['engineer']))
                    self.assertTrue(hub.submit('/agent permissions'), hub.notice)
                    wait_for(lambda: 'engineer' not in hub._command_pending)
                    self.assertEqual(hub._get_command_backend('engineer', hub.manager.sessions['engineer']).permissions('engineer')['mode'], 'ask')
                    self.assertEqual(trace.read_text(encoding='utf-8').splitlines(),
                                     ['initialize', 'session/new', 'initialize', 'session/load'])
                    self.assertFalse(marker.exists())
                    self.assertFalse(hub.manager.sessions['engineer'].approvals)
                    self.assertTrue(hub.submit('/role discard'), hub.notice)
                    self.assertTrue(hub.submit('explicitly run local fixture'), hub.notice)
                    wait_for(lambda: bool(hub.manager.sessions['engineer'].approvals))
                    self.assertFalse(marker.exists())
                    handle = next(handle for handle, item in hub._request_handles.items()
                                  if item[0] == 'engineer' and item[2] in hub.manager.sessions['engineer'].approvals.values())
                    self.assertTrue(hub.submit(f'/approve {handle} allow'), hub.notice)
                    wait_for(lambda: marker.exists() and hub.manager.sessions['engineer'].status == 'ready')
                    wait_for(lambda: 'resumed command output' in hub.responses['engineer'])
                    self.assertEqual(marker.read_text(), 'ran')
                    self.assertEqual(trace.read_text(encoding='utf-8').splitlines().count('session/prompt'), 1)
            finally:
                hub.close()
