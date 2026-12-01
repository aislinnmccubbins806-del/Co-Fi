"""Opt-in API function calls retain strict boundaries before agent dispatch."""
import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from companion_cli.hub.api_session import ApiSession
from companion_cli.hub.transport import TransportError
from test_api_session import Backend, response


DEFINITION = {'type': 'function', 'function': {'name': 'reviewer', 'description': 'Review input',
    'parameters': {'type': 'object', 'properties': {'input': {'type': 'string'}},
                   'required': ['input'], 'additionalProperties': False}}}


def tool_response(name='reviewer', arguments='{"input":"Inspect parser"}', identifier='call-1'):
    return {'version': 1, 'status': 200, 'body': {'choices': [{'finish_reason': 'tool_calls',
        'message': {'role': 'assistant', 'content': None, 'tool_calls': [
            {'id': identifier, 'type': 'function', 'function': {'name': name, 'arguments': arguments}}]}}]}}


class ApiToolTests(unittest.TestCase):
    def session(self, directory):
        session = ApiSession(Path(directory) / 'backend.exe', Path(directory), 'https://api.example/chat/', 'API_KEY')
        session.start()
        return session

    @patch('companion_cli.hub.api_session.RustCommandBackend', Backend)
    def test_opt_in_dispatch_and_complete_history_are_frozen(self):
        with tempfile.TemporaryDirectory() as directory:
            session = self.session(directory)
            runner = Mock()
            runner.call.return_value = 'Review found one issue'
            definitions = [copy.deepcopy(DEFINITION)]
            session.configure_tools(definitions, runner)
            definitions[0]['function']['name'] = 'mutated'
            try:
                with patch.object(session.backend, 'request', side_effect=[tool_response(), response('Final answer')]) as request:
                    self.assertEqual(session.prompt('Review this'), {'text': 'Final answer'})
                    first_payload = request.call_args_list[0].args[1]['payload']
                    self.assertEqual(first_payload['tools'][0]['function']['name'], 'reviewer')
                    self.assertFalse(first_payload['parallel_tool_calls'])
                    final_payload = request.call_args_list[1].args[1]['payload']
                    self.assertEqual([item['role'] for item in final_payload['messages']], ['user', 'assistant', 'tool'])
                    self.assertEqual(final_payload['messages'][-1]['content'], 'Review found one issue')
                    runner.begin.assert_called_once_with()
                    runner.call.assert_called_once_with('reviewer', 'Inspect parser')
                    runner.end.assert_called_once_with()
                    self.assertEqual([item['role'] for item in session._messages], ['user', 'assistant', 'tool', 'assistant'])
            finally:
                session.close()

    @patch('companion_cli.hub.api_session.RustCommandBackend', Backend)
    def test_unknown_malformed_or_parallel_calls_do_not_dispatch(self):
        multiple = tool_response()
        multiple['body']['choices'][0]['message']['tool_calls'].append(copy.deepcopy(multiple['body']['choices'][0]['message']['tool_calls'][0]))
        cases = [tool_response(name='unconfigured'), tool_response(arguments='{"input":1}'),
                 tool_response(arguments='{"input":"a","input":"b"}'),
                 tool_response(arguments='{"input":"a","command":"delete"}'), multiple,
                 response('partial', reason='length')]
        for result in cases:
            with self.subTest(result=result), tempfile.TemporaryDirectory() as directory:
                session = self.session(directory)
                runner = Mock()
                session.configure_tools([DEFINITION], runner)
                session.backend.result = result
                try:
                    with self.assertRaises(TransportError):
                        session.prompt('task')
                    runner.call.assert_not_called()
                    runner.end.assert_called_once_with()
                    self.assertFalse(session._messages)
                    with self.assertRaisesRegex(TransportError, 'Previous API outcome'):
                        session.prompt('task')
                    runner.begin.assert_called_once_with()
                finally:
                    session.close()

    @patch('companion_cli.hub.api_session.RustCommandBackend', Backend)
    def test_repeated_ids_and_round_limit_stop_before_extra_dispatch(self):
        for rounds, limit, expected_calls in (([tool_response(), tool_response()], 20, 1),
                ([tool_response(identifier='a'), tool_response(identifier='b'), tool_response(identifier='c')], 3, 2)):
            with tempfile.TemporaryDirectory() as directory:
                session = self.session(directory)
                runner = Mock()
                runner.call.return_value = 'result'
                session.configure_tools([DEFINITION], runner)
                try:
                    with patch.object(session.backend, 'request', side_effect=rounds), \
                         patch('companion_cli.hub.api_session.MAX_MODEL_ROUNDS', limit):
                        with self.assertRaises(TransportError):
                            session.prompt('task')
                    self.assertEqual(runner.call.call_count, expected_calls)
                    runner.end.assert_called_once_with()
                finally:
                    session.close()

    @patch('companion_cli.hub.api_session.RustCommandBackend', Backend)
    def test_callback_error_and_failed_begin_are_not_retried(self):
        for failed_method in ('begin', 'call', 'end'):
            with self.subTest(failed_method=failed_method), tempfile.TemporaryDirectory() as directory:
                session = self.session(directory)
                runner = Mock()
                runner.call.return_value = 'result'
                getattr(runner, failed_method).side_effect = RuntimeError('failed lifecycle')
                session.configure_tools([DEFINITION], runner)
                try:
                    with patch.object(session.backend, 'request', side_effect=[tool_response(), response()]):
                        with self.assertRaisesRegex(RuntimeError, 'failed lifecycle'):
                            session.prompt('task')
                    runner.begin.assert_called_once_with()
                    runner.end.assert_called_once_with()
                    self.assertTrue(session._uncertain)
                    self.assertFalse(session._messages)
                    if failed_method == 'begin':
                        runner.call.assert_not_called()
                    else:
                        runner.call.assert_called_once()
                finally:
                    session.close()

    @patch('companion_cli.hub.api_session.RustCommandBackend', Backend)
    def test_default_no_tools_and_idle_only_configuration(self):
        with tempfile.TemporaryDirectory() as directory:
            session = self.session(directory)
            try:
                self.assertNotIn('tools', session._payload(session.model, [], []))
                session._busy = True
                with self.assertRaisesRegex(ValueError, 'idle'):
                    session.configure_tools([DEFINITION], Mock())
                session._busy = False
                with self.assertRaises(ValueError):
                    session.configure_tools([DEFINITION, DEFINITION], Mock())
                session.configure_tools([DEFINITION], Mock())
                session.configure_tools([], None)
                session.backend.result = tool_response()
                with self.assertRaises(TransportError):
                    session.prompt('task')
            finally:
                session.close()
