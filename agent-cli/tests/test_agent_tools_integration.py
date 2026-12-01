import os
import queue
import tempfile
import time
import threading
import sys
import json
import unittest
from collections import deque
from pathlib import Path
from unittest.mock import Mock, patch

from companion_cli.hub.terminal import Hub
from companion_cli.hub.api_session import ApiSession


class Helper:
    def __init__(self, replies):
        self.replies = list(replies)
        self.prompts = []
    def start(self): return 'local-helper'
    def prompt(self, text):
        self.prompts.append(text)
        return {'text': self.replies.pop(0)}
    def next_event(self, timeout=None):
        time.sleep(min(timeout or .01, .01))
        raise queue.Empty
    def close(self): pass


@unittest.skipUnless(os.environ.get('COFAI_RUST_BACKEND_TEST'), 'Rust policy backend not configured')
class AgentToolIntegrationTests(unittest.TestCase):
    def test_delegation_cannot_bypass_target_guided_setup(self):
        from companion_cli.hub.agent_setup import AgentSetup
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), command_backend_executable=Path(os.environ['COFAI_RUST_BACKEND_TEST']))
            helper = Helper(['must not be sent'])
            try:
                self.add(hub, 'reviewer', helper)
                self.assertTrue(hub.submit('/tool add review reviewer 1 "Review"'))
                session = hub.manager.sessions['reviewer']
                setup = AgentSetup(name='reviewer', stage='model', session=session, context='Reviewed context')
                hub._agent_setup = setup
                self.assertTrue(hub.submit('/tool call review "Premature task"'), hub.notice)
                self.pump(hub, lambda: hub._tools.workflow is not None and not hub._tools.workflow.is_alive())
                self.assertEqual(helper.prompts, [])
                self.assertIs(hub._agent_setup, setup)
                self.assertIsNone(session.tool_owner)
            finally:
                hub.close()

    def test_post_dispatch_logging_failure_keeps_helper_and_delivers_response(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), command_backend_executable=Path(os.environ['COFAI_RUST_BACKEND_TEST']))
            release = threading.Event()
            class WaitingHelper(Helper):
                def prompt(self, text):
                    self.prompts.append(text)
                    release.wait(10)
                    return {'text': 'observed helper response'}
            helper = WaitingHelper([])
            try:
                self.add(hub, 'reviewer', helper)
                hub.submit('/tool add review reviewer 1 "Review input"')
                with patch.object(hub, '_log_message', side_effect=OSError('disk unavailable')):
                    self.assertTrue(hub.submit('/tool call review "Task"'), hub.notice)
                    self.pump(hub, lambda: bool(helper.prompts))
                    self.assertIn('Helper task submitted', hub.notice)
                    self.assertIsNotNone(hub.manager.sessions['reviewer'].tool_owner)
                    self.assertTrue(hub._tools.calls)
                release.set()
                self.pump(hub, lambda: hub._tools.latest == 'Agent tool call completed.')
                self.assertEqual(len(helper.prompts), 1)
                self.assertIn('observed helper response', hub.responses['reviewer'])
                self.assertIsNone(hub.manager.sessions['reviewer'].tool_owner)
            finally:
                release.set()
                hub.close()

    def test_native_json_rejects_text_workflow_but_single_call_stays_exact(self):
        class NativeHelper(Helper):
            accepts_structured_tool_input = True
            def prompt(self, text):
                json.loads(text)
                return super().prompt(text)

        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), command_backend_executable=Path(os.environ['COFAI_RUST_BACKEND_TEST']))
            helper = NativeHelper(['native result'])
            try:
                self.add(hub, 'native', helper)
                self.assertTrue(hub.submit('/tool add native_call native 2 "Native helper"'), hub.notice)
                self.assertFalse(hub.submit('/workflow run native_call 1 \'{"test":1}\''))
                self.assertIn('exact JSON', hub.notice)
                self.assertIsNone(hub._tools.workflow)
                self.assertEqual(helper.prompts, [])
                self.assertTrue(hub.submit('/tool call native_call \'{"test":1}\''), hub.notice)
                self.pump(hub, lambda: hub._tools.latest == 'Agent tool call completed.')
                self.assertEqual(helper.prompts, ['{"test":1}'])
            finally:
                hub.close()

    def test_acp_startup_receives_scoped_mcp_configuration_without_prompt(self):
        from companion_cli.hub.providers import Provider
        root = Path(__file__).resolve().parents[2]
        fixture = root / 'scripts/fixtures/acp_setup_preview.py'
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), command_backend_executable=Path(os.environ['COFAI_RUST_BACKEND_TEST']))
            log = Path(directory) / 'protocol.jsonl'
            try:
                self.add(hub, 'reviewer', Helper(['not called']))
                hub.submit('/tool add review reviewer 1 "Review input"')
                provider = Provider('fixture', sys.executable, 'acp', ('-u', str(fixture), str(log)))
                with patch('companion_cli.hub.terminal.load_providers', return_value={'fixture': provider}):
                    self.assertTrue(hub.submit('/agent new fixture boss --tools review'), hub.notice)
                self.pump(hub, lambda: hub.manager.sessions['boss'].status == 'ready')
                records = [json.loads(line) for line in log.read_text().splitlines()]
                create = next(record for record in records if record.get('method') == 'session/new')
                servers = create['params']['mcpServers']
                self.assertEqual(servers[0]['name'], 'cofai-agent-tools')
                self.assertEqual({entry['name'] for entry in servers[0]['env']}, {'COFAI_TOOL_BRIDGE_ADDR', 'COFAI_TOOL_BRIDGE_TOKEN'})
                parent = hub._tools.identity('boss')
                self.assertEqual(hub._tools.grants[parent], {'review'})
                self.assertFalse(any(record.get('method') == 'session/prompt' for record in records))
            finally:
                hub.close()

    def test_revoked_or_expired_queued_call_is_never_dispatched(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), command_backend_executable=Path(os.environ['COFAI_RUST_BACKEND_TEST']))
            helper = Helper(['must not be used'])
            try:
                self.add(hub, 'reviewer', helper)
                self.add(hub, 'boss', Helper([]))
                hub.manager.sessions['boss'].provider = 'kiro'
                hub.submit('/tool add review reviewer 2 "Review"')
                hub.submit('/tool grant boss review')
                controller = hub._tools
                parent = controller.identity('boss')
                run = controller.rpc('run_start', {'parent': parent})['run_id']
                reserved = controller.rpc('reserve', {'run_id': run, 'tool': 'review', 'input': 'No dispatch'})
                hub.manager.sessions['boss'].status = 'running'
                hub.manager.sessions['boss'].busy = True
                self.assertTrue(hub.submit('/tool revoke boss review'), hub.notice)
                call = dict(reserved, run_id=run, done=threading.Event(), output=None, error=None, session=None,
                            owner=object(), abandoned=False, lock=threading.Lock(), deadline=time.monotonic()+120, stop_event=None)
                controller.incoming.put(call)
                hub.poll()
                self.assertTrue(call['done'].is_set())
                self.assertIsNotNone(call['error'])
                self.assertFalse(helper.prompts)
                controller.rpc('run_end', {'run_id': run})
                hub.manager.sessions['boss'].status = 'ready'
                hub.manager.sessions['boss'].busy = False
                hub.submit('/tool grant boss review')
                run = controller.rpc('run_start', {'parent': parent})['run_id']
                reserved = controller.rpc('reserve', {'run_id': run, 'tool': 'review', 'input': 'Expired'})
                call = dict(reserved, run_id=run, done=threading.Event(), output=None, error=None, session=None,
                            owner=object(), abandoned=False, lock=threading.Lock(), deadline=time.monotonic()-1, stop_event=None)
                controller.incoming.put(call)
                hub.poll()
                self.assertTrue(call['done'].is_set())
                self.assertFalse(helper.prompts)
            finally:
                hub.close()

    def test_actual_mcp_proxy_calls_live_helper_through_loopback(self):
        from companion_cli.hub.transport import JsonRpcProcess
        executable = Path(os.environ['COFAI_RUST_BACKEND_TEST']).with_name('cofai-agent-tool-mcp.exe')
        if not executable.is_file():
            self.skipTest('Rust MCP proxy not built')
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), command_backend_executable=Path(os.environ['COFAI_RUST_BACKEND_TEST']))
            helper = Helper(['MCP helper response'])
            transport = None
            try:
                self.add(hub, 'reviewer', helper)
                self.add(hub, 'boss', Helper([]))
                hub.manager.sessions['boss'].provider = 'kiro'
                self.assertTrue(hub.submit('/tool add review reviewer 1 "Review input"'), hub.notice)
                self.assertTrue(hub.submit('/tool grant boss review'), hub.notice)
                self.assertTrue(hub.submit('/tool bridge boss'), hub.notice)
                controller = hub._tools
                token = controller.bridge_tokens[controller.identity('boss')]
                transport = JsonRpcProcess([str(executable)], Path(directory), env_overrides={
                    'COFAI_TOOL_BRIDGE_ADDR': controller.bridge.address,
                    'COFAI_TOOL_BRIDGE_TOKEN': token})
                transport.start()
                result = transport.request('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'test', 'version': '1'}})
                self.assertEqual(result['protocolVersion'], '2025-06-18')
                transport.notify('notifications/initialized', {})
                listed = transport.request('tools/list', {})
                self.assertEqual([tool['name'] for tool in listed['tools']], ['review'])
                output = []
                worker = threading.Thread(target=lambda: output.append(transport.request('tools/call', {'name': 'review', 'arguments': {'input': 'MCP task'}})), daemon=True)
                worker.start()
                self.pump(hub, lambda: not worker.is_alive())
                worker.join()
                self.assertNotIn('isError', output[0]) if 'isError' not in output[0] else self.assertFalse(output[0]['isError'])
                self.assertIn('MCP helper response', str(output[0]))
                self.assertEqual(len(helper.prompts), 1)
                exhausted = transport.request('tools/call', {'name': 'review', 'arguments': {'input': 'Again'}})
                self.assertTrue(exhausted['isError'])
                self.assertEqual(len(helper.prompts), 1)
            finally:
                if transport is not None:
                    transport.close()
                hub.close()

    def pump(self, hub, predicate, seconds=8):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            hub.poll()
            if predicate(): return
            time.sleep(.01)
        self.fail('Timed out: ' + hub.notice + '\n' + str(dict(hub.lines)))

    def add(self, hub, name, adapter):
        hub.manager.add(name, lambda: adapter, provider='api')
        hub.lines[name] = deque(maxlen=2000)
        hub.responses[name] = ''
        hub.current_response[name] = ''
        hub.scroll[name] = 0
        hub.session_providers[name] = 'test'
        self.pump(hub, lambda: hub.manager.sessions[name].status == 'ready' and hub.manager.sessions[name].events.empty())

    def test_until_done_calls_twice_with_feedback_and_rust_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), command_backend_executable=Path(os.environ['COFAI_RUST_BACKEND_TEST']))
            helper = Helper(['Need another pass.', 'Reviewed.\nDONE'])
            try:
                self.add(hub, 'reviewer', helper)
                self.assertTrue(hub.submit('/tool add review reviewer 3 "Review the supplied input"'), hub.notice)
                self.assertTrue(hub.submit('/workflow run review 3 "Check the plan"'), hub.notice)
                self.pump(hub, lambda: not hub._tools.workflow.is_alive())
                hub.poll()
                self.assertEqual(len(helper.prompts), 2)
                self.assertIn('Need another pass.', helper.prompts[1])
                self.assertIn('declared done', hub._tools.latest)
                self.assertFalse(hub.submit('/workflow run review 4 "Check again"'))
                self.assertIsNone(hub.manager.sessions['reviewer'].tool_owner)
            finally:
                hub.close()

    def test_api_parent_calls_existing_agent_and_gets_tool_result(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), command_backend_executable=Path(os.environ['COFAI_RUST_BACKEND_TEST']))
            helper = Helper(['Found one issue.'])
            backend = Mock()
            backend.start.return_value = {'api_request_versions': [1]}
            replies = [
                {'version': 1, 'valid': True, 'network_started': False},
                {'version': 1, 'status': 200, 'body': {'choices': [{'finish_reason': 'tool_calls', 'message': {'role': 'assistant', 'content': None, 'tool_calls': [{'id': 'c1', 'type': 'function', 'function': {'name': 'review', 'arguments': '{"input":"Check parser"}'}}]}}]}},
                {'version': 1, 'status': 200, 'body': {'choices': [{'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': 'I incorporated the review.'}}]}},
            ]
            backend.transport.request.side_effect = replies
            try:
                self.add(hub, 'reviewer', helper)
                with patch('companion_cli.hub.api_session.RustCommandBackend', return_value=backend):
                    parent = ApiSession(Path('unused'), Path(directory), 'https://example.test/chat', 'TEST_KEY', 'example')
                self.add(hub, 'boss', parent)
                hub.selected = hub.names().index('boss')
                self.assertTrue(hub.submit('/tool add review reviewer 1 "Review code"'), hub.notice)
                self.assertTrue(hub.submit('/tool grant boss review'), hub.notice)
                self.assertTrue(hub.submit('Plan the parser change'), hub.notice)
                self.pump(hub, lambda: hub.responses.get('boss') == 'I incorporated the review.')
                self.assertEqual(len(helper.prompts), 1)
                sent = backend.transport.request.call_args_list[-1].args[1]['payload']['messages']
                self.assertTrue(any(m.get('role') == 'tool' and m.get('content') == 'Found one issue.' for m in sent))
                self.assertEqual(helper.prompts[0], 'Review code\n\nTask input:\nCheck parser')
            finally:
                hub.close()
