"""User setup and presentation for the Rust YouTube service. No token handling."""
import json
import os
import queue
import threading
import uuid
import webbrowser
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from .craft_session import CraftSession
from .session_store import validate_session_name
from .transport import JsonRpcProcess

SETUP = [
    '1. Create/select your Google Cloud project: https://console.cloud.google.com/',
    '2. Enable YouTube Data API v3 for that project.',
    '3. Configure Google Auth Platform branding/audience. For testing, add your own Google account as a test user.',
    '4. Create an OAuth client with application type Desktop app; download its client JSON to a private local folder.',
    '5. /youtube new channel creates the helper. /youtube connect "C:\\path\\client.json" opens Google consent.',
    '6. Choose the account/Brand identity for the intended channel. Inspect /youtube status afterward.',
    'Google consent grants the YouTube scope needed for reads, uploads and publishing. Cof-Ai exposes only its listed tools.',
    'Rust keeps tokens encrypted for your Windows account under LocalAppData/CofAi/youtube; never paste tokens into prompts.',
    'Upload private first, inspect its processing, then request publish separately. Every native action requires review.',
    'Google testing/verification status and quotas may limit access or token lifetime; see docs/manual/youtube.md.',
]


class YoutubeSession(CraftSession):
    def __init__(self, backend_executable, workspace):
        service = Path(backend_executable).with_name('cofai-youtube-service.exe').resolve(strict=True)
        home = Path(os.environ.get('COFAI_YOUTUBE_HOME', str(Path(os.environ.get('LOCALAPPDATA', str(Path.home() / 'AppData/Local'))) / 'CofAi/youtube')))
        self.backend = JsonRpcProcess([str(service), str(workspace), str(home)], Path(workspace), jsonrpc=False)
        self.app = 'YouTube'
        self.workspace = str(workspace)
        self.session_id = 'youtube-' + uuid.uuid4().hex
        self.transport = SimpleNamespace(events=queue.Queue(maxsize=64))
        self._decision = threading.Event()
        self._cancel = threading.Event()
        self._closed = threading.Event()
        self._lock = threading.Lock()
        self._pending = None
        self._allowed = False

    def review_title(self):
        return ('YouTube action: inspect tool, channel, file, metadata and visibility below.\n'
                'prepare_upload is local only. upload_private sends the video privately.\n'
                'publish makes the selected video PUBLIC. Approval is for this exact action only.\n')


class YoutubeController:
    def __init__(self):
        self.worker = None
        self.results = queue.Queue()

    def command(self, hub, args):
        action = args[0].lower() if args else 'help'
        if action in ('help', 'setup') and len(args) <= 1:
            hub._show_list('YouTube setup', SETUP + ['/youtube new NAME | /youtube doctor | /youtube connect CLIENT.json | /youtube status | /youtube jobs | /youtube disconnect',
                '/app tools | /app describe TOOL | /app task REQUEST.json | /app audit',
                'Register this helper with /tool add, then explicitly grant it to parent agents.'])
            return
        if action == 'new' and len(args) == 2:
            if hub._agent_setup is not None:
                raise ValueError('Finish or cancel guided agent setup first')
            if any(isinstance(s.adapter, YoutubeSession) for s in hub.manager.sessions.values()):
                raise ValueError('A YouTube helper already exists; select it')
            name = validate_session_name(args[1])
            if any(n.casefold() == name.casefold() for n in hub.names()):
                raise ValueError('Session name exists')
            previous = hub.active()
            hub.manager.add(name, lambda: YoutubeSession(hub._command_backend_executable, hub.workspace), provider='kiro')
            hub.lines[name] = deque(['[YouTube helper: Rust transport; separate approval for each action. /youtube setup]'], maxlen=2000)
            hub.responses[name] = hub.current_response[name] = ''
            hub.scroll[name] = 0
            hub.session_providers[name] = 'youtube'
            hub.session_transports[name] = 'rust HTTPS'
            hub._drafts[previous] = hub.draft
            hub.selected = hub.names().index(name)
            hub.draft = ''
            hub.notice = 'YouTube helper starting. Ready does not mean an account is connected. /youtube status'
            return
        name = hub.active()
        session = hub.manager.sessions.get(name)
        if session is None or not isinstance(session.adapter, YoutubeSession):
            raise ValueError('Select a YouTube helper; /youtube new NAME')
        if self.worker is not None:
            raise ValueError('A YouTube account operation is in progress')
        with session.lock:
            if session.busy or session.status != 'ready' or session.tool_owner is not None:
                raise ValueError('Wait for the YouTube helper to become ready')
            if action == 'connect' and len(args) == 2:
                path = Path(args[1]).expanduser()
                if not path.is_absolute():
                    path = hub.workspace / path
                # Account auth is user-only; this method is never exposed as an agent tool.
                session.busy = True
                session.status = 'connecting'
                def work():
                    try:
                        begun = session.adapter.backend.request('connect_begin', {'client_file': str(path)})
                        url = begun['authorization_url']
                        if not url.startswith('https://accounts.google.com/o/oauth2/v2/auth?'):
                            raise ValueError('Unexpected authorization URL')
                        self.results.put((name, session, 'url', url))
                        webbrowser.open(url)
                        result = session.adapter.backend.request('connect_finish', {}, timeout=190)
                        self.results.put((name, session, 'done', json.dumps(result, ensure_ascii=False)))
                    except Exception:
                        self.results.put((name, session, 'failed', 'Google connection did not finish. Check client type, API enablement, test-user access and consent. No tokens are displayed. Reopen the helper if the connection stopped.'))
                self.worker = threading.Thread(target=work, daemon=True, name='cofai-youtube-consent')
                self.worker.start()
                hub.notice = 'Opening Google consent in your browser; select the intended channel. This does not upload or publish.'
                return
            if action not in ('status', 'jobs', 'doctor', 'disconnect') or len(args) != 1:
                raise ValueError('Use /youtube setup for commands')
            result = session.adapter.backend.request(action, {})
        hub._show_list('YouTube ' + action, [json.dumps(result, ensure_ascii=False, indent=2)])

    def poll(self, hub):
        from .terminal import safe_text
        changed = False
        while True:
            try:
                name, session, kind, content = self.results.get_nowait()
            except queue.Empty:
                break
            changed = True
            if hub.manager.sessions.get(name) is not session or session.closed.is_set():
                continue
            if kind == 'url':
                hub.lines[name].append('If the browser did not open, copy this local sign-in link:\n' + safe_text(content))
            else:
                with session.lock:
                    session.busy = False
                    session.status = 'ready' if kind == 'done' else 'error'
                hub.lines[name].append('[YouTube account] ' + safe_text(content))
                hub.notice = 'YouTube account setup finished; inspect the channel identity above.' if kind == 'done' else content
                if kind == 'failed':
                    threading.Thread(target=session.adapter.close, daemon=True).start()
        if self.worker is not None and not self.worker.is_alive():
            self.worker = None
        return changed
