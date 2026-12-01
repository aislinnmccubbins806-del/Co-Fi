"""End-to-end ACP kill through the hub and real Rust runner, no AI service."""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from companion_cli.hub.providers import Provider
from companion_cli.hub.terminal import Hub


FIXTURE = r'''import json,sys,time
marker, python = sys.argv[1:]
prompt_id = None
terminal_id = None
kill_result = wait_result = None
probe_count = 0
def send(message):
    print(json.dumps({'jsonrpc':'2.0', **message}), flush=True)
def params():
    return {'sessionId':'s','terminalId':terminal_id}
def ask_output():
    global probe_count
    probe_count += 1
    if probe_count > 100:
        raise RuntimeError('child did not report readiness')
    send({'id':'probe','method':'terminal/output','params':params()})
def try_final_output():
    if kill_result is not None and wait_result is not None:
        send({'id':'final-output','method':'terminal/output','params':params()})
for line in sys.stdin:
    message=json.loads(line)
    method=message.get('method')
    request_id=message.get('id')
    if method=='initialize':
        assert message['params']['clientCapabilities'].get('terminal') is True
        send({'id':request_id,'result':{'protocolVersion':1,'agentCapabilities':{}}})
    elif method=='session/new':
        send({'id':request_id,'result':{'sessionId':'s'}})
    elif method=='session/prompt':
        prompt_id=request_id
        program="import pathlib,sys,time; print('ready',flush=True); time.sleep(2); pathlib.Path(sys.argv[1]).write_text('escaped')"
        send({'id':'create','method':'terminal/create','params':{'sessionId':'s','command':python,'args':['-c',program,marker]}})
    elif request_id=='create':
        assert 'error' not in message, message
        terminal_id=message['result']['terminalId']
        ask_output()
    elif request_id=='probe':
        assert 'error' not in message, message
        if 'ready' in message['result']['output']:
            send({'id':'wait','method':'terminal/wait_for_exit','params':params()})
            send({'id':'kill','method':'terminal/kill','params':params()})
        else:
            time.sleep(0.025)
            ask_output()
    elif request_id=='wait':
        assert 'error' not in message, message
        wait_result=message['result']
        assert 'exitCode' in wait_result and wait_result['exitCode'] is None, wait_result
        try_final_output()
    elif request_id=='kill':
        assert 'error' not in message, message
        kill_result=message['result']
        assert kill_result=={}, kill_result
        try_final_output()
    elif request_id=='final-output':
        assert 'error' not in message, message
        output=message['result']
        assert 'ready' in output['output'], output
        assert output['exitStatus']['exitCode'] is None, output
        result={'wait':wait_result,'output':output['output'],'exitStatus':output['exitStatus']}
        send({'method':'session/update','params':{'sessionId':'s','update':{'sessionUpdate':'agent_message_chunk','content':{'type':'text','text':'KILL_FIXTURE_OK:'+json.dumps(result)}}}})
        send({'id':'release','method':'terminal/release','params':params()})
    elif request_id=='release':
        assert 'error' not in message, message
        assert message['result']=={}, message
        send({'id':prompt_id,'result':{'stopReason':'end_turn'}})
'''


@unittest.skipUnless(os.name == 'nt' and os.environ.get('COFAI_RUST_BACKEND_TEST'),
                     'Windows Rust backend executable not configured')
class HubAcpKillIntegrationTests(unittest.TestCase):
    def test_kill_and_wait_keep_output_and_never_claim_success(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture, marker = root / 'fixture.py', root / 'escaped'
            fixture.write_text(FIXTURE, encoding='utf-8')
            provider = Provider('fixture', sys.executable, 'acp', (str(fixture), str(marker), sys.executable))
            hub = Hub(root, command_backend_executable=Path(os.environ['COFAI_RUST_BACKEND_TEST']))

            def wait_for(predicate):
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    hub.poll()
                    if predicate():
                        return
                    session = hub.manager.sessions.get('engineer')
                    if session is not None and session.status in {'error', 'disconnected'}:
                        self.fail(f"Provider disconnected: {list(hub.lines.get('engineer', []))}")
                    time.sleep(.02)
                self.fail(f"Timed out: {list(hub.lines.get('engineer', []))}")

            try:
                with patch('companion_cli.hub.terminal.load_providers', return_value={'fixture': provider}), \
                     patch('companion_cli.hub.terminal.load_provider_homes', return_value={}):
                    self.assertTrue(hub.submit('/agent new fixture engineer --terminal'), hub.notice)
                    wait_for(lambda: hub.manager.sessions['engineer'].status == 'ready')
                    self.assertTrue(hub.submit('/agent permissions automatic'), hub.notice)
                    wait_for(lambda: 'engineer' not in hub._command_pending)
                    self.assertTrue(hub.submit('run local kill fixture'), hub.notice)
                    wait_for(lambda: 'KILL_FIXTURE_OK:' in hub.responses.get('engineer', ''))
                    wait_for(lambda: hub.manager.sessions['engineer'].status == 'ready')
                    payload = hub.responses['engineer'].split('KILL_FIXTURE_OK:', 1)[1]
                    result = json.loads(payload)
                    self.assertIsNone(result['wait']['exitCode'])
                    self.assertIsNone(result['exitStatus']['exitCode'])
                    self.assertIn('ready', result['output'])
                    self.assertFalse(hub.manager.sessions['engineer'].approvals)
                    time.sleep(2.2)
                    self.assertFalse(marker.exists())
                    self.assertEqual(hub.manager.sessions['engineer'].status, 'ready')
            finally:
                hub.close()
