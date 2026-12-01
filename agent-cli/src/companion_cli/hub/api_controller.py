"""Presentation and asynchronous user-requested API workflow orchestration."""
import json
import queue
import threading
from pathlib import Path

from .api_workflows import freeai_presets, load_workflows, save_workflows, remove_workflow
from .rust_command_backend import RustCommandBackend


class ApiController:
    def __init__(self):
        self.draft = None
        self.worker = None
        self.results = queue.Queue()
        self.backend = None
        self.lock = threading.Lock()
        self.closed = False
        self.last_result = None

    def command(self, hub, args):
        from .terminal import safe_text
        action = args[0].casefold() if args else 'help'
        if action == 'help' and len(args) <= 1:
            hub._show_list('API workflows', [
                '/api setup freeai [KEY_ENV_NAME] — install presets without making a request',
                '/api add NAME HTTPS_ENDPOINT KEY_ENV_NAME chat|json [MODEL]',
                '/api list | /api show NAME | /api remove NAME',
                '/new agent freeai NAME — chat through Rust using the configured key',
                '/api run NAME PAYLOAD.json — preview a JSON POST; /api send confirms it',
                '/api review | /api discard | /api result — review draft or redisplay last result',
                'Keys come from the named environment variable in the launching shell, never a prompt.',
                'Requests may spend tokens/money. No retries, automatic media downloads, or model tools.'])
        elif action == 'setup' and len(args) in (2, 3) and args[1].casefold() == 'freeai':
            from .providers import load_providers
            if 'freeai' in load_providers():
                raise ValueError('Provider name freeai already exists; inspect /api list or /providers')
            save_workflows(freeai_presets(args[2] if len(args) == 3 else 'FREE_AI_API_KEY'))
            hub.notice = 'Free.ai presets saved. Set FREE_AI_API_KEY (or your chosen variable) before launching Cof-Ai. /api list'
        elif action == 'add' and len(args) in (5, 6):
            from .providers import load_providers
            if args[1] in load_providers():
                raise ValueError('Provider name already exists; choose a distinct API workflow name')
            save_workflows([dict(name=args[1], endpoint=args[2], key_env=args[3], kind=args[4], model=args[5] if len(args) == 6 else '')])
            hub.notice = 'API workflow saved locally. No request sent. /api show ' + args[1]
        elif action == 'remove' and len(args) == 2:
            remove_workflow(args[1])
            hub.notice = 'API workflow removed; existing sessions and frozen requests are unchanged.'
        elif action == 'list' and len(args) == 1:
            hub._show_list('API workflows', [f"{c['name']}: {c['kind']} | {c['endpoint']} | key variable: {c['key_env']}" for c in load_workflows().values()])
        elif action == 'show' and len(args) == 2:
            config = load_workflows().get(args[1])
            if config is None:
                raise ValueError('API workflow not found')
            hub._show_list('API settings (no secret values)', [json.dumps(config, indent=2), 'Cost/availability is not verified. Chat ready means local configuration ready.'])
        elif action == 'run' and len(args) == 3:
            if self.draft is not None or self.worker is not None:
                raise ValueError('Finish the running request or /api discard the existing draft first')
            config = load_workflows().get(args[1])
            if config is None:
                raise ValueError('API workflow not found')
            path = Path(args[2]).expanduser()
            if not path.is_absolute():
                path = hub.workspace / path
            with path.open('rb') as file:
                data = file.read(16001)
            if len(data) > 16000:
                raise ValueError('Workflow payload exceeds the 16000-byte review limit')
            payload = json.loads(data)
            if not isinstance(payload, dict):
                raise ValueError('Workflow payload must be a JSON object')
            if config['model']:
                payload.setdefault('model', config['model'])
            owner = hub.active()
            self.draft = (dict(config), payload, hub.workspace, owner, hub.manager.sessions.get(owner))
            self.review(hub)
        elif action == 'review' and len(args) == 1:
            self.review(hub)
        elif action == 'result' and len(args) == 1:
            if self.last_result is None:
                raise ValueError('No API workflow result in this run')
            hub._show_list('Last API workflow result (local display only)', [self.last_result])
        elif action == 'discard' and len(args) == 1:
            self.draft = None
            hub.notice = 'API draft discarded. A running request is not cancelled.'
        elif action == 'send' and len(args) == 1:
            if self.worker is not None:
                raise ValueError('An API request is already running; its outcome is pending')
            if self.draft is None:
                raise ValueError('Stage a request with /api run first')
            config, payload, workspace, owner, session = self.draft
            if hub.workspace != workspace or hub.active() != owner or hub.manager.sessions.get(owner) is not session:
                raise ValueError('Return to the workspace and session that staged this API request, or discard it')
            def work():
                backend = None
                try:
                    backend = RustCommandBackend(hub._command_backend_executable, workspace)
                    with self.lock:
                        if self.closed:
                            return
                        self.backend = backend
                    backend.start()
                    with self.lock:
                        if self.closed:
                            return
                    result = backend.transport.request('api.request', dict(origin='user', endpoint=config['endpoint'], key_env=config['key_env'], method='POST', payload=payload, timeout_ms=120000), timeout=130)
                    if not isinstance(result, dict) or not isinstance(result.get('status'), int):
                        raise ValueError('Invalid API backend result; outcome may be unknown')
                    if not 200 <= result['status'] < 300:
                        output = f"API returned HTTP {result['status']}; response body withheld. No retry performed."
                    else:
                        output = 'API HTTP ' + str(result['status']) + '\n' + json.dumps(result.get('body'), ensure_ascii=False, indent=2)
                        if len(output) > 32000:
                            output = output[:32000] + '\n[API display truncated]'
                    self.results.put((owner, session, workspace, config['name'], output))
                except Exception:
                    self.results.put((owner, session, workspace, config['name'], 'API request failed or timed out; outcome may be unknown. Check key configuration, endpoint and service status before retrying. No automatic retry.'))
                finally:
                    if backend is not None:
                        backend.close()
                    with self.lock:
                        self.backend = None
            self.worker = threading.Thread(target=work, daemon=True, name='cofai-api-workflow')
            try:
                self.worker.start()
            except BaseException:
                self.worker = None
                raise
            self.draft = None
            hub.notice = 'API request sent through Rust; waiting for result. Closing cannot undo remote work or charges.'
        else:
            raise ValueError('Unknown API command or arguments; use /api')

    def review(self, hub):
        if self.draft is None:
            raise ValueError('No staged API request')
        config, payload, workspace, owner, session = self.draft
        hub._show_list('Review API request (not sent)', [
            f"Workflow: {config['name']} | POST {config['endpoint']}",
            f"Credential variable: {config['key_env']} (value hidden)",
            f"Owner: {owner or 'local hub'} | workspace: {workspace}",
            json.dumps(payload, ensure_ascii=False, indent=2),
            'This sends exactly the payload above to the shown service and may incur charges, including premium models.',
            '/api send to authorize this request; /api discard to cancel the draft.'])

    def poll(self, hub):
        from .terminal import safe_text
        try:
            owner, session, workspace, name, output = self.results.get_nowait()
        except queue.Empty:
            return False
        # Keep worker ownership until the backend cleanup finishes.
        if self.worker is not None:
            self.worker.join(timeout=0)
            if self.worker.is_alive():
                self.results.put((owner, session, workspace, name, output))
                return False
        self.worker = None
        rendered = '[API result: ' + name + ']\n' + safe_text(output)
        self.last_result = rendered
        if hub.workspace == workspace and owner is not None and hub.manager.sessions.get(owner) is session:
            hub.lines[owner].append(rendered)
            if owner != hub.active():
                hub.unread.add(owner)
        else:
            hub.system_lines.append(rendered)
        hub.notice = 'API request finished. Use /api result to inspect it; response is not automatically sent to agents.'
        return True

    def close(self):
        with self.lock:
            self.closed = True
            backend = self.backend
        errors = []
        if backend is not None:
            try:
                backend.close()
            except Exception as error:
                errors.append(error)
        if self.worker is not None:
            try:
                self.worker.join(timeout=2)
            except Exception as error:
                errors.append(error)
        if errors:
            raise errors[0]
