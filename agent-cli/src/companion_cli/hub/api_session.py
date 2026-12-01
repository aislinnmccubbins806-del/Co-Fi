"""Bounded text-only API conversations; Rust owns authentication and HTTP."""
from __future__ import annotations

import json
import queue
import re
import copy
import threading
import uuid
from pathlib import Path

from .rust_command_backend import RustCommandBackend
from .transport import TransportError


MAX_MESSAGES = 64
MAX_REQUEST_BYTES = 128_000
MAX_REPLY_CHARS = 100_000
MAX_MODEL_ROUNDS = 20
MAX_TOOL_INPUT_CHARS = 16_000
MAX_TOOL_OUTPUT_CHARS = 32_000


class ApiSession:
    def __init__(self, backend_executable: Path, workspace: Path, endpoint: str,
                 key_env: str, model: str = 'qwen7b', models: list[str] | None = None):
        self.backend = RustCommandBackend(backend_executable, workspace)
        self.endpoint = endpoint
        self.key_env = key_env
        self.model = self._model_id(model)
        catalog = [self.model] if models is None else models
        if not isinstance(catalog, list) or len(catalog) > 500:
            raise ValueError('Configured model list must contain at most 500 IDs')
        self.models = list(dict.fromkeys(self._model_id(item) for item in catalog))
        self.session_id = None
        self._messages: list[dict] = []
        self._tool_definitions = []
        self._tool_runner = None
        self._closed = threading.Event()
        self._lock = threading.Lock()
        self._uncertain = False
        self._busy = False

    @staticmethod
    def _model_id(model):
        if not isinstance(model, str) or not model.strip() or model.strip() != model or len(model) > 256 or not model.isprintable():
            raise ValueError('Model ID must be 1-256 printable characters')
        return model

    def _request(self, payload):
        return {'origin': 'user', 'endpoint': self.endpoint, 'key_env': self.key_env,
                'method': 'POST', 'payload': payload, 'timeout_ms': 120_000}

    def start(self):
        capabilities = self.backend.start()
        try:
            versions = capabilities.get('api_request_versions')
            if not isinstance(versions, list) or not versions or any(type(value) is not int for value in versions) or 1 not in versions:
                raise TransportError('Rust backend does not support API requests; rebuild it')
            # Configuration validation is local. Neither credentials nor model
            # availability have been checked at this point.
            result = self.backend.transport.request('api.validate', self._request({}), timeout=10)
            if (not isinstance(result, dict) or type(result.get('version')) is not int or result.get('version') != 1
                    or result.get('valid') is not True or result.get('network_started') is not False):
                raise TransportError('Rust backend returned an invalid API validation result')
            with self._lock:
                if self._closed.is_set():
                    raise TransportError('API session closed during startup')
                self.session_id = 'local-api-' + uuid.uuid4().hex
                return self.session_id
        except BaseException:
            self.backend.close()
            raise

    def configure_tools(self, definitions, runner):
        """Install only user-approved function tools; no model can alter this set."""
        if not isinstance(definitions, list) or len(definitions) > 32:
            raise ValueError('Expected at most 32 tool definitions')
        expected = {'type': 'object', 'properties': {'input': {'type': 'string'}},
                    'required': ['input'], 'additionalProperties': False}
        names = set()
        for tool in definitions:
            function = tool.get('function') if isinstance(tool, dict) else None
            if (not isinstance(tool, dict) or set(tool) != {'type', 'function'} or tool['type'] != 'function'
                    or not isinstance(function, dict) or not {'name', 'parameters'} <= set(function)
                    or set(function) - {'name', 'description', 'parameters'}
                    or not isinstance(function['name'], str)
                    or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,63}', function['name'])
                    or function['name'] in names or function['parameters'] != expected
                    or not isinstance(function.get('description', ''), str)
                    or len(function.get('description', '')) > 2000):
                raise ValueError('Invalid or duplicate text-input function definition')
            names.add(function['name'])
        if definitions and not all(callable(getattr(runner, method, None)) for method in ('begin', 'call', 'end')):
            raise ValueError('Tool runner must implement begin, call and end')
        with self._lock:
            if self._busy or self._closed.is_set() or self._uncertain:
                raise ValueError('Configure tools only while the API session is idle')
            self._tool_definitions = copy.deepcopy(definitions)
            self._tool_runner = runner if definitions else None

    @staticmethod
    def _payload(model, messages, definitions):
        payload = {'model': model, 'messages': messages, 'stream': False}
        if definitions:
            payload['tools'] = definitions
            payload['tool_choice'] = 'auto'
            payload['parallel_tool_calls'] = False
        if len(messages) >= MAX_MESSAGES or len(json.dumps(payload, ensure_ascii=False).encode('utf-8')) > MAX_REQUEST_BYTES:
            raise ValueError('API conversation reached its local history limit; start a new session. No further request sent.')
        return payload

    @staticmethod
    def _choice(result):
        if (not isinstance(result, dict) or type(result.get('version')) is not int or result.get('version') != 1
                or type(result.get('status')) is not int):
            raise TransportError('API returned an invalid response envelope; outcome is unknown')
        if not 200 <= result['status'] < 300:
            raise TransportError(f"API returned HTTP {result['status']}; no response text accepted")
        body = result.get('body')
        choices = body.get('choices') if isinstance(body, dict) else None
        choice = choices[0] if isinstance(choices, list) and len(choices) == 1 else None
        message = choice.get('message') if isinstance(choice, dict) else None
        if not isinstance(message, dict) or message.get('role') != 'assistant' or message.get('function_call'):
            raise TransportError('API response is not a supported assistant message')
        return choice, message

    @staticmethod
    def _tool_call(message, allowed, used_ids):
        calls = message.get('tool_calls')
        if not isinstance(calls, list) or len(calls) != 1:
            raise TransportError('Exactly one function call per model response is supported; no tool was dispatched')
        call = calls[0]
        function = call.get('function') if isinstance(call, dict) else None
        if (not isinstance(call, dict) or set(call) != {'id', 'type', 'function'} or call['type'] != 'function'
                or not isinstance(call['id'], str) or not 1 <= len(call['id']) <= 128
                or not call['id'].isprintable() or call['id'] in used_ids
                or not isinstance(function, dict) or set(function) != {'name', 'arguments'}
                or not isinstance(function['name'], str) or function['name'] not in allowed
                or not isinstance(function['arguments'], str) or len(function['arguments']) > 100_000):
            raise TransportError('Invalid, unknown or repeated API tool call; no tool was dispatched')
        def unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError('Duplicate argument')
                result[key] = value
            return result
        try:
            arguments = json.loads(function['arguments'], object_pairs_hook=unique)
        except (ValueError, RecursionError):
            raise TransportError('Invalid API tool arguments; no tool was dispatched') from None
        if (not isinstance(arguments, dict) or set(arguments) != {'input'}
                or not isinstance(arguments['input'], str) or not arguments['input'].strip()
                or len(arguments['input']) > MAX_TOOL_INPUT_CHARS or '\x00' in arguments['input']):
            raise TransportError('API tool requires exactly one bounded input string; no tool was dispatched')
        content = message.get('content')
        if content is not None and (not isinstance(content, str) or len(content) > MAX_REPLY_CHARS):
            raise TransportError('Invalid API assistant content alongside tool call')
        # Keep only protocol fields that were actually checked.
        assistant = {'role': 'assistant', 'content': content, 'tool_calls': [copy.deepcopy(call)]}
        return call['id'], function['name'], arguments['input'], assistant

    def _run_turn(self, model, messages, definitions, runner):
        allowed = {tool['function']['name'] for tool in definitions}
        used_ids = {call['id'] for message in messages for call in message.get('tool_calls', [])}
        try:
            if runner is not None:
                runner.begin()
            for round_index in range(MAX_MODEL_ROUNDS):
                if self._closed.is_set():
                    raise TransportError('API session closed; remote outcome may be unknown')
                payload = self._payload(model, messages, definitions)
                result = self.backend.transport.request('api.request', self._request(payload), timeout=150)
                choice, message = self._choice(result)
                if choice.get('finish_reason') == 'stop' and not message.get('tool_calls'):
                    reply = message.get('content')
                    if not isinstance(reply, str) or not reply.strip() or len(reply) > MAX_REPLY_CHARS:
                        raise TransportError('API response is not a completed bounded text reply')
                    return reply, [*messages, {'role': 'assistant', 'content': reply}]
                if choice.get('finish_reason') != 'tool_calls' or runner is None:
                    raise TransportError('API response is partial or requests tools that are not configured')
                if round_index + 1 >= MAX_MODEL_ROUNDS:
                    raise TransportError('API model round limit reached; no additional tool dispatched')
                call_id, name, text, assistant = self._tool_call(message, allowed, used_ids)
                # Ensure retaining this call fits before dispatching an action.
                self._payload(model, [*messages, assistant, {'role': 'tool', 'tool_call_id': call_id, 'content': ''}], definitions)
                if self._closed.is_set():
                    raise TransportError('API session closed before tool dispatch')
                used_ids.add(call_id)
                output = runner.call(name, text)
                if not isinstance(output, str) or len(output) > MAX_TOOL_OUTPUT_CHARS:
                    raise TransportError('Tool runner returned invalid or oversized output; it will not be retried')
                messages = [*messages, assistant, {'role': 'tool', 'tool_call_id': call_id, 'content': output}]
            raise TransportError('API model round limit reached')
        finally:
            # End also runs if begin raises; runners must tolerate failed begin.
            if runner is not None:
                runner.end()

    def prompt(self, text):
        with self._lock:
            if not self.session_id or self._closed.is_set():
                raise TransportError('API session is closed or not ready')
            if self._uncertain:
                raise TransportError('Previous API outcome is unknown or invalid; create a new session before sending again')
            if self._busy:
                raise ValueError('API session already has an active request')
            if not isinstance(text, str) or not text.strip():
                raise ValueError('Prompt cannot be empty')
            messages = [*self._messages, {'role': 'user', 'content': text}]
            definitions, runner = self._tool_definitions, self._tool_runner
            model = self.model
            self._payload(model, messages, definitions)
            self._busy = True
        try:
            reply, history = self._run_turn(model, messages, definitions, runner)
            with self._lock:
                if self._closed.is_set():
                    raise TransportError('API session closed; remote outcome may be unknown')
                self._messages = history
            return {'text': reply}
        except Exception:
            with self._lock:
                self._uncertain = True
            raise
        finally:
            with self._lock:
                self._busy = False

    def list_models(self):
        return {'models': [{'id': model, 'name': model} for model in self.models],
                'current': self.model, 'source': 'config', 'has_more': False}

    def set_model(self, model):
        model = self._model_id(model)
        with self._lock:
            if self._busy or self._closed.is_set() or self._uncertain:
                raise ValueError('API session is not ready for a model change')
            self.model = model

    def next_event(self, timeout=None):
        # This non-streaming adapter has no unsolicited server events. Polling
        # remains interruptible on shutdown without owning a transport queue.
        self._closed.wait(0.2 if timeout is None else timeout)
        raise queue.Empty

    def close(self):
        self._closed.set()
        self.backend.close()
