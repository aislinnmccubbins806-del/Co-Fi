import json
import queue
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from companion_cli.hub.api_session import ApiSession, MAX_REQUEST_BYTES
from companion_cli.hub.manager import SessionManager
from companion_cli.hub.transport import TransportError


def response(text='reply', reason='stop'):
    return {'version': 1, 'status': 200, 'body': {'choices': [
        {'finish_reason': reason, 'message': {'role': 'assistant', 'content': text}}]}}


class Backend:
    def __init__(self, *args):
        self.transport = self
        self.calls = []
        self.result = response()
        self.closed = False

    def start(self):
        return {'api_request_versions': [1]}

    def request(self, method, params, **kwargs):
        self.calls.append((method, json.loads(json.dumps(params))))
        if method == 'api.validate':
            return {'version': 1, 'valid': True, 'network_started': False}
        if isinstance(self.result, Exception):
            raise self.result
        return self.result

    def close(self):
        self.closed = True


class ApiSessionTests(unittest.TestCase):
    def make(self, directory):
        return ApiSession(Path(directory) / 'backend.exe', Path(directory),
                          'https://api.free.ai/v1/chat/', 'FREE_AI_API_KEY', models=['qwen7b'])

    @patch('companion_cli.hub.api_session.RustCommandBackend', Backend)
    def test_start_rejects_malformed_validation_without_a_prompt(self):
        with tempfile.TemporaryDirectory() as directory:
            session = self.make(directory)
            with patch.object(session.backend, 'request', return_value={'version': 1, 'valid': True, 'network_started': True}) as request:
                with self.assertRaisesRegex(TransportError, 'validation result'):
                    session.start()
                self.assertEqual(request.call_args.args[0], 'api.validate')
                self.assertIsNone(session.session_id)
                self.assertTrue(session.backend.closed)

    @patch('companion_cli.hub.api_session.RustCommandBackend', Backend)
    def test_local_start_bounded_conversation_and_model_catalog(self):
        with tempfile.TemporaryDirectory() as directory:
            first, other = self.make(directory), self.make(directory)
            try:
                self.assertTrue(first.start().startswith('local-api-'))
                other.start()
                self.assertEqual([item[0] for item in first.backend.calls], ['api.validate'])
                self.assertEqual(first.list_models()['source'], 'config')
                self.assertEqual(first.prompt('hello'), {'text': 'reply'})
                first.set_model('chosen-model')
                first.prompt('follow up')
                payload = first.backend.calls[-1][1]['payload']
                self.assertEqual(payload['model'], 'chosen-model')
                self.assertEqual(payload['messages'], [
                    {'role': 'user', 'content': 'hello'}, {'role': 'assistant', 'content': 'reply'},
                    {'role': 'user', 'content': 'follow up'}])
                self.assertFalse(payload['stream'])
                self.assertEqual(other._messages, [])
                self.assertNotIn('Authorization', json.dumps(first.backend.calls))
            finally:
                first.close()
                other.close()

    @patch('companion_cli.hub.api_session.RustCommandBackend', Backend)
    def test_history_limit_rejects_without_request_or_truncation(self):
        with tempfile.TemporaryDirectory() as directory:
            session = self.make(directory)
            session.start()
            try:
                with self.assertRaisesRegex(ValueError, 'history limit'):
                    session.prompt('x' * MAX_REQUEST_BYTES)
                self.assertEqual([item[0] for item in session.backend.calls], ['api.validate'])
                self.assertEqual(session._messages, [])
            finally:
                session.close()

    @patch('companion_cli.hub.api_session.RustCommandBackend', Backend)
    def test_error_and_incomplete_replies_never_become_history_or_retry(self):
        cases = [response(reason='length'), {'version': 1, 'status': 429, 'body': None, 'error': 'rate limit'},
                 response(), TransportError('outcome unknown')]
        cases[2]['body']['choices'][0]['message']['tool_calls'] = [{'id': 'tool-1'}]
        for result in cases:
            with self.subTest(result=type(result).__name__), tempfile.TemporaryDirectory() as directory:
                session = self.make(directory)
                session.start()
                session.backend.result = result
                try:
                    with self.assertRaises(TransportError):
                        session.prompt('hello')
                    self.assertEqual(session._messages, [])
                    with self.assertRaisesRegex(TransportError, 'Previous API outcome'):
                        session.prompt('hello')
                    self.assertEqual(len(session.backend.calls), 2)
                finally:
                    session.close()

    @patch('companion_cli.hub.api_session.RustCommandBackend', Backend)
    def test_manager_completion_and_local_model_selection(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = SessionManager()
            session = manager.add('api', lambda: self.make(directory), provider='api')
            try:
                self.assertEqual(session.events.get(timeout=2)['type'], 'ready')
                self.assertFalse(manager.set_model('api', 'chosen'))
                manager.send('api', 'hello')
                event = session.events.get(timeout=2)
                self.assertEqual(event['type'], 'completed')
                self.assertEqual(event['final_text'], 'reply')
                self.assertEqual(session.status, 'ready')
                session.busy = True
                with self.assertRaisesRegex(RuntimeError, 'does not support remote cancellation'):
                    manager.cancel('api')
                self.assertFalse(session.cancel_pending)
                self.assertFalse(session.cancel_in_flight)
            finally:
                manager.close()

    @patch('companion_cli.hub.api_session.RustCommandBackend', Backend)
    def test_close_interrupts_event_wait_and_prevents_requests(self):
        with tempfile.TemporaryDirectory() as directory:
            session = self.make(directory)
            session.start()
            session.close()
            started = time.monotonic()
            with self.assertRaises(queue.Empty):
                session.next_event(timeout=10)
            self.assertLess(time.monotonic() - started, 1)
            with self.assertRaisesRegex(TransportError, 'closed'):
                session.prompt('hello')
            self.assertEqual(len(session.backend.calls), 1)
