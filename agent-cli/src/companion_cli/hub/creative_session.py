"""Local creative application session with explicit Rust command approval."""
import json
import queue
import tempfile
import threading
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

from .rust_command_backend import RustCommandBackend
from .transport import TransportError


class CreativeSession:
    accepts_structured_tool_input = True
    supports_resume = False
    tool_wait_seconds = 630

    def __init__(self, backend_executable, workspace, executable, bridge_script):
        self.workspace = Path(workspace)
        self.executable = str(executable)
        self.bridge_script = str(bridge_script)
        self.backend = RustCommandBackend(backend_executable, workspace)
        self.transport = SimpleNamespace(events=queue.Queue(maxsize=64))
        self.session_id = 'creative-' + uuid.uuid4().hex
        self._cancel = threading.Event()
        self._closed = threading.Event()
        self._decision = threading.Event()
        self._lock = threading.Lock()
        self._proposal = None
        self._allowed = False

    def start(self):
        self.backend.start()
        self.backend.open_session('creative')
        return self.session_id

    def prepare_prompt(self):
        self._cancel.clear()
        self._decision.clear()

    def prompt(self, text):
        request = json.loads(text)
        if not isinstance(request, dict) or set(request) != {'scene', 'output_dir'} or not isinstance(request['output_dir'], str):
            raise ValueError('Blender tool input must be JSON with scene and output_dir')
        output = Path(request['output_dir'])
        if not output.is_absolute():
            output = self.workspace / output
        with tempfile.TemporaryDirectory(prefix='.cofai-creative-', dir=self.workspace) as staging:
            input_file = Path(staging) / 'scene.json'
            input_file.write_text(json.dumps(request['scene'], ensure_ascii=False), encoding='utf-8')
            plan = self.backend.transport.request('creative.plan', {
                'app': 'blender', 'operation': 'create_scene', 'executable': self.executable,
                'bridge_script': self.bridge_script, 'input_file': str(input_file), 'output_dir': str(output)}, timeout=15)
            proposal = self.backend.propose_agent('creative', plan['proposal'])
            if proposal.get('status') != 'pending' or type(proposal.get('id')) is not int:
                raise TransportError('Creative operation did not enter explicit review')
            identifier = proposal['id']
            with self._lock:
                self._proposal = identifier
                self._allowed = False
            self.transport.events.put({'id': identifier, 'method': 'session/request_permission', 'params': {
                'sessionId': self.session_id,
                'toolCall': {'title': 'Create a new Blender scene and PNG render. Review the frozen scene and output paths:\n' +
                            json.dumps({'scene': plan['scene'], 'outputs': plan['outputs'], 'input_sha256': plan.get('input_sha256')}, ensure_ascii=False, indent=2)},
                'options': [{'optionId': 'allow', 'name': 'Create and render this scene', 'kind': 'allow_once'},
                            {'optionId': 'deny', 'name': 'Do not run Blender', 'kind': 'reject_once'}]}})
            deadline = time.monotonic() + 300
            while not self._decision.wait(.05):
                if self._cancel.is_set() or self._closed.is_set() or time.monotonic() >= deadline:
                    with self._lock:
                        self.backend.withdraw('creative', identifier)
                        self._proposal = None
                    return {'stopReason': 'cancelled'}
            with self._lock:
                if not self._allowed or self._cancel.is_set() or self._closed.is_set():
                    if self._allowed:
                        self.backend.withdraw('creative', identifier)
                    self._proposal = None
                    return {'stopReason': 'cancelled'}
            started = self.backend.start_command('creative', identifier)
            if started.get('state') != 'launch_requested' or started.get('proposal_id') != identifier:
                raise TransportError('Blender launch outcome is unknown; no retry')
            cancel_sent = False
            while True:
                status = self.backend.command_status('creative', identifier)
                if status.get('state') not in {'launching', 'running', 'finished'}:
                    raise TransportError('Blender command status is invalid; outcome unknown')
                if status.get('state') == 'finished':
                    outcome = status.get('outcome', {})
                    with self._lock:
                        self._proposal = None
                    if outcome.get('kind') == 'unknown':
                        raise TransportError('Blender outcome is unknown; no retry')
                    self.backend.release_command('creative', identifier)
                    if outcome.get('kind') in {'cancelled', 'timed_out'}:
                        return {'stopReason': 'cancelled'}
                    if outcome.get('kind') != 'exited' or outcome.get('detail') != 0:
                        raise TransportError('Blender failed; any partial output is retained. No retry or overwrite.')
                    blend = Path(plan['outputs']['blend'])
                    render = Path(plan['outputs']['render'])
                    if not blend.is_file() or not render.is_file():
                        raise TransportError('Blender exited but expected output files are missing')
                    with blend.open('rb') as file:
                        if file.read(7) != b'BLENDER':
                            raise TransportError('Blender scene has an invalid file header')
                    with render.open('rb') as file:
                        if file.read(8) != b'\x89PNG\r\n\x1a\n':
                            raise TransportError('Blender render is not a PNG')
                    result = json.dumps({'app': 'blender', 'exit_code': 0, 'blend': str(blend), 'render': str(render),
                                         'render_bytes': render.stat().st_size, 'visual_review_required': True})
                    self.transport.events.put({'method': 'session/update', 'params': {'sessionId': self.session_id,
                        'update': {'sessionUpdate': 'agent_message_chunk', 'content': {'type': 'text', 'text': result}}}})
                    return {'stopReason': 'end_turn'}
                if (self._cancel.is_set() or self._closed.is_set()) and not cancel_sent:
                    self.backend.cancel_command('creative', identifier)
                    cancel_sent = True
                time.sleep(.05)

    def next_event(self, timeout=None):
        return self.transport.events.get(timeout=timeout)

    def respond_permission(self, request_id, choice):
        with self._lock:
            if self._proposal != request_id or self._decision.is_set() or choice not in {'allow', 'deny'}:
                raise ValueError('Creative review is missing, already answered or has an invalid choice')
            self.backend.decide('creative', request_id, choice == 'allow')
            self._allowed = choice == 'allow'
            self._decision.set()

    def cancel(self):
        self._cancel.set()
        return True

    def list_models(self):
        raise ValueError('This is a local application tool, not a model session')

    def close(self):
        self._closed.set()
        self._cancel.set()
        self.backend.close()
