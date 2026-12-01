"""UI adapter for Rust-owned native Craft MCP sessions and reviewed tool calls."""
import json
import queue
import threading
import time
import uuid
from pathlib import Path
from types import SimpleNamespace
from .transport import JsonRpcProcess, TransportError, RemoteRpcError


class CraftSession:
    accepts_structured_tool_input = True
    supports_resume = False
    tool_wait_seconds = 630

    def review_title(self):
        return f'{self.app} native tool. Read/write scope: {self.workspace}\n'

    def __init__(self, backend_executable, workspace, executable, app):
        service = Path(backend_executable).with_name('cofai-craft-service.exe').resolve(strict=True)
        self.backend = JsonRpcProcess([str(service), app, str(executable), str(workspace)], Path(workspace), jsonrpc=False)
        self.app = app
        self.workspace = str(workspace)
        self.session_id = 'craft-' + uuid.uuid4().hex
        self.transport = SimpleNamespace(events=queue.Queue(maxsize=64))
        self._decision = threading.Event()
        self._cancel = threading.Event()
        self._closed = threading.Event()
        self._lock = threading.Lock()
        self._pending = None
        self._allowed = False

    def start(self):
        self.backend.start()
        try:
            self.backend.request('open', {}, timeout=45)
        except BaseException:
            self.backend.close()
            raise
        return self.session_id

    def catalogue(self, name=None):
        return self.backend.request('describe' if name else 'tools', {'name': name} if name else {})

    def prepare_prompt(self):
        self._decision.clear()
        self._cancel.clear()

    def emit(self, result):
        # Binary previews are not text responses. Keep their metadata, not base64.
        if isinstance(result, dict) and isinstance(result.get('content'), list):
            result = dict(result, content=[
                {'type': item.get('type'), 'mimeType': item.get('mimeType'), 'binary_omitted': True}
                if isinstance(item, dict) and item.get('type') in ('image', 'audio') else item
                for item in result['content']])
        text = json.dumps(result, ensure_ascii=False)
        complete = True
        if len(text) > 30000 or len(text.encode('utf-8')) > 60000:
            complete = False
            text = json.dumps({'isError': True, 'result_omitted': True,
                'message': 'Craft returned more than the transcript limit. The operation may have completed. Inspect a smaller scope; do not replay mutations.'})
        self.transport.events.put({'method': 'session/update', 'params': {'sessionId': self.session_id,
            'update': {'sessionUpdate': 'agent_message_chunk', 'content': {'type': 'text', 'text': text}}}})
        return complete

    def prompt(self, text):
        try:
            return self._prompt(text)
        except ValueError as error:
            self.emit({'isError': True, 'message': str(error), 'native_call_sent': False})
            return {'stopReason': 'invalid_input'}

    def _prompt(self, text):
        request = json.loads(text)
        if not isinstance(request, dict) or set(request) != {'tool', 'arguments'} or not isinstance(request['arguments'], dict):
            raise ValueError('Craft input must contain tool and arguments')
        if request['tool'] == '@list' and not request['arguments']:
            self.emit(self.catalogue())
            return {'stopReason': 'end_turn'}
        if request['tool'] == '@describe' and set(request['arguments']) == {'name'}:
            name = request['arguments']['name']
            if not isinstance(name, str) or not name:
                raise ValueError('Describe requires a nonempty tool name')
            try:
                self.emit(self.catalogue(name))
            except RemoteRpcError as error:
                raise ValueError(error.message) from error
            return {'stopReason': 'end_turn'}
        try:
            staged = self.backend.request('stage', request)
        except RemoteRpcError as error:
            self.emit({'isError': True, 'message': error.message, 'native_call_sent': False})
            return {'stopReason': 'request_rejected'}
        identifier = staged['id']
        with self._lock:
            self._pending = identifier
            self._allowed = False
        self.transport.events.put({'id': identifier, 'method': 'session/request_permission', 'params': {
            'sessionId': self.session_id,
            'toolCall': {'title': self.review_title() +
                         json.dumps(staged['request'], ensure_ascii=False, indent=2)},
            'options': [{'optionId': 'allow', 'name': 'Yes - run this tool once', 'kind': 'allow_once'},
                        {'optionId': 'deny', 'name': 'No - do not run', 'kind': 'reject_once'}]}})
        deadline = time.monotonic() + 300
        while not self._decision.wait(.05):
            if self._cancel.is_set() or self._closed.is_set() or time.monotonic() >= deadline:
                with self._lock:
                    self.backend.request('withdraw', {'id': identifier})
                    self._pending = None
                return {'stopReason': 'cancelled'}
        with self._lock:
            self._pending = None
            if not self._allowed:
                return {'stopReason': 'cancelled'}
            if self._cancel.is_set() or self._closed.is_set():
                self.backend.request('withdraw', {'id': identifier})
                return {'stopReason': 'cancelled'}
        result = self.backend.request('run', {'id': identifier}, timeout=310)
        complete = self.emit({'app': self.app, 'result': self._text_result(result),
                   'verification': 'Native tool response only; inspect saved artifacts to verify the task.'})
        if not complete:
            return {'stopReason': 'result_too_large'}
        if result.get('isError') is True:
            return {'stopReason': 'tool_error'}
        return {'stopReason': 'end_turn'}

    @staticmethod
    def _text_result(result):
        if isinstance(result, dict) and isinstance(result.get('content'), list):
            return dict(result, content=[{'type': item.get('type'), 'mimeType': item.get('mimeType'), 'binary_omitted': True}
                if isinstance(item, dict) and item.get('type') in ('image', 'audio') else item for item in result['content']])
        return result

    def respond_permission(self, request_id, choice):
        with self._lock:
            if request_id != self._pending or self._decision.is_set() or choice not in ('allow', 'deny'):
                raise ValueError('Craft review is stale or choice is invalid')
            self.backend.request('decide', {'id': request_id, 'allow': choice == 'allow'})
            self._allowed = choice == 'allow'
            self._decision.set()

    def next_event(self, timeout=None):
        return self.transport.events.get(timeout=timeout)

    def cancel(self):
        # During a native call, stopping the process cannot prove its writes were rolled back.
        self._cancel.set()
        if self._pending is None:
            self.backend.close()
            raise TransportError('Craft connection closed; in-flight outcome may be unknown. Inspect artifacts before a new session.')
        return True

    def close(self):
        self._closed.set()
        self._cancel.set()
        self.backend.close()
