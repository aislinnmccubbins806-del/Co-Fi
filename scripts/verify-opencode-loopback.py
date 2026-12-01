"""Exercise installed OpenCode through Cof-Ai with a local model simulator.

Uses an isolated temporary profile and dummy credential; no authenticated
service is contacted. Requires a native OpenCode executable.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent-cli" / "src"))
from companion_cli.hub.providers import Provider, find_opencode_executable
from companion_cli.hub.terminal import Hub


class Simulator(BaseHTTPRequestHandler):
    calls: list[dict] = []
    cancel_started = threading.Event()
    release_cancel = threading.Event()
    live_started = threading.Event()
    release_live = threading.Event()
    permission_marker: str | None = None
    permission_sent = False
    permission_lock = threading.Lock()
    parallel_markers: dict[str, str] = {}
    parallel_sent: set[str] = set()
    terminal_mode = False
    terminal_sent = False

    def log_message(self, _format: str, *args: object) -> None:
        pass

    def do_GET(self) -> None:
        if self.path != "/v1/models":
            self.send_error(404)
            return
        data = json.dumps({"object": "list", "data": [{"id": "cofai-fixture", "object": "model"}]}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:
        size = int(self.headers.get("Content-Length", "0"))
        if self.path != "/v1/chat/completions" or not 0 < size <= 5_000_000:
            self.send_error(400)
            return
        body = json.loads(self.rfile.read(size))
        type(self).calls.append(body)
        text = "HELLO_FROM_ONE" if "FIRST_USER_MARKER" in json.dumps(body.get("messages", [])) else "HELLO_FROM_TWO"
        base = {"id": "chatcmpl-fixture", "object": "chat.completion.chunk", "created": 1,
                "model": body.get("model", "cofai-fixture")}
        if type(self).terminal_mode and "TERMINAL_USER_MARKER" in json.dumps(body.get("messages", [])[-1:]):
            with type(self).permission_lock:
                first_request = not type(self).terminal_sent
                type(self).terminal_sent = True
            if first_request:
                arguments = json.dumps({"command": "echo COFAI_TERMINAL_FIXTURE"})
                tool = {**base, "choices": [{"index": 0, "delta": {"role": "assistant", "tool_calls": [
                    {"index": 0, "id": "terminal_fixture", "type": "function", "function": {"name": "shell", "arguments": arguments}}]}, "finish_reason": None}]}
                end = {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}],
                       "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7}}
                data = (f"data: {json.dumps(tool)}\n\ndata: {json.dumps(end)}\n\ndata: [DONE]\n\n").encode()
                self.send_response(200)
                self.send_header("content-type", "text/event-stream")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
        recent = json.dumps(body.get("messages", [])[-1:])
        parallel_key = next((key for key in type(self).parallel_markers if key in recent), None)
        if parallel_key or (type(self).permission_marker and "PERMISSION_USER_MARKER" in recent):
            with type(self).permission_lock:
                if parallel_key:
                    first_request = parallel_key not in type(self).parallel_sent
                    type(self).parallel_sent.add(parallel_key)
                    marker = type(self).parallel_markers[parallel_key]
                else:
                    first_request = not type(self).permission_sent
                    type(self).permission_sent = True
                    marker = type(self).permission_marker
            if first_request:
                arguments = json.dumps({"path": marker, "content": "temporary permission fixture"})
                tool = {**base, "choices": [{"index": 0, "delta": {"role": "assistant", "tool_calls": [
                    {"index": 0, "id": "call_fixture", "type": "function", "function": {"name": "write", "arguments": arguments}}]}, "finish_reason": None}]}
                end = {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}],
                       "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7}}
                data = (f"data: {json.dumps(tool)}\n\ndata: {json.dumps(end)}\n\ndata: [DONE]\n\n").encode()
                self.send_response(200)
                self.send_header("content-type", "text/event-stream")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
        if "CANCEL_USER_MARKER" in json.dumps(body.get("messages", [])[-1:]):
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.end_headers()
            chunk = {**base, "choices": [{"index": 0, "delta": {"role": "assistant", "content": "PARTIAL"}, "finish_reason": None}]}
            try:
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                self.wfile.flush()
                type(self).cancel_started.set()
                type(self).release_cancel.wait(20)
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            return
        if "LIVE_SNAPSHOT_MARKER" in json.dumps(body.get("messages", [])[-1:]):
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.end_headers()
            first = {**base, "choices": [{"index": 0, "delta": {"role": "assistant", "content": "SNAPSHOT_EARLY"}, "finish_reason": None}]}
            later = {**base, "choices": [{"index": 0, "delta": {"content": "_LATE_TEXT"}, "finish_reason": None}]}
            end = {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                   "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7}}
            try:
                self.wfile.write(f"data: {json.dumps(first)}\n\n".encode())
                self.wfile.flush()
                type(self).live_started.set()
                if type(self).release_live.wait(20):
                    self.wfile.write((f"data: {json.dumps(later)}\n\ndata: {json.dumps(end)}\n\ndata: [DONE]\n\n").encode())
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            return
        chunks = [
            {**base, "choices": [{"index": 0, "delta": {"role": "assistant", "content": text}, "finish_reason": None}]},
            {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
             "usage": {"prompt_tokens": 5, "completion_tokens": 1, "total_tokens": 6}},
        ]
        data = ("".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n").encode()
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--opencode-executable", default=find_opencode_executable())
    parser.add_argument("--rust-provider-service", help="explicitly test the experimental Rust provider service")
    parser.add_argument("--select-rust-in-cli", action="store_true", help="select the Rust service through /transport instead of an environment variable")
    parser.add_argument("--check-cancel", action="store_true", help="interrupt a slow local simulated turn")
    parser.add_argument("--check-live-share", action="store_true", help="review a frozen partial response between sessions")
    parser.add_argument("--check-resume", action="store_true", help="test advertised session restoration without an automatic prompt")
    parser.add_argument("--check-permission", action="store_true", help="deny a simulated temporary file write")
    parser.add_argument("--check-parallel-permissions", action="store_true", help="allow one and deny one independent concurrent simulated write request")
    parser.add_argument("--check-terminal", action="store_true", help="probe opt-in ACP terminal callbacks with a harmless simulated command")
    args = parser.parse_args()
    if not args.opencode_executable or not Path(args.opencode_executable).is_file():
        parser.error("Native OpenCode executable not found")
    if args.select_rust_in_cli and not args.rust_provider_service:
        parser.error("--select-rust-in-cli requires --rust-provider-service")
    executable = str(Path(args.opencode_executable).resolve())
    Simulator.calls = []
    Simulator.cancel_started.clear()
    Simulator.release_cancel.clear()
    Simulator.live_started.clear()
    Simulator.release_live.clear()
    Simulator.permission_marker = None
    Simulator.permission_sent = False
    Simulator.parallel_markers = {}
    Simulator.parallel_sent = set()
    Simulator.terminal_mode = args.check_terminal
    Simulator.terminal_sent = False
    incomplete = False
    server = ThreadingHTTPServer(("127.0.0.1", 0), Simulator)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with tempfile.TemporaryDirectory(prefix="cofai-opencode-model-") as directory:
            root = Path(directory)
            profile = root / "profile"
            profile.mkdir()
            config = {"model": "cofai/cofai-fixture", "providers": {"cofai": {
                "name": "Cof-Ai local simulator", "env": ["COFAI_FIXTURE_KEY"],
                "package": "@opencode/ai/providers/openai-compatible",
                "settings": {"baseURL": f"http://127.0.0.1:{server.server_port}/v1"},
                "models": {"cofai-fixture": {"name": "Local fixture"}}}}}
            if args.check_permission or args.check_terminal or args.check_parallel_permissions:
                config['permission'] = {'*': 'ask'}
            if args.check_permission:
                Simulator.permission_marker = str(root / 'permission-marker.txt')
            if args.check_parallel_permissions:
                Simulator.parallel_markers = {f'PARALLEL_PERMISSION_{name.upper()}': str(root / f'parallel-{name}.txt')
                                              for name in ('one', 'two')}
            (root / "opencode.json").write_text(json.dumps(config), encoding="utf-8")
            preserved = {key: value for key, value in os.environ.items() if key.upper() in {
                "PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "PROCESSOR_ARCHITECTURE"}}
            preserved.update({"HOME": str(profile), "USERPROFILE": str(profile), "APPDATA": str(profile / "appdata"),
                              "LOCALAPPDATA": str(profile / "localappdata"), "XDG_CONFIG_HOME": str(profile / "config"),
                              "XDG_DATA_HOME": str(profile / "data"), "XDG_CACHE_HOME": str(profile / "cache"),
                              "COFAI_FIXTURE_KEY": "local-only-test", "NO_PROXY": "127.0.0.1,localhost"})
            if args.rust_provider_service and not args.select_rust_in_cli:
                preserved["COFAI_EXPERIMENTAL_RUST_PROVIDER_SERVICE"] = str(Path(args.rust_provider_service).resolve(strict=True))
            provider = Provider("opencode", executable, "acp", ("acp",), builtin_opencode=True)
            with patch.dict(os.environ, preserved, clear=True), \
                 patch("companion_cli.hub.terminal.load_providers", return_value={"opencode": provider}), \
                 patch("companion_cli.hub.terminal.load_provider_homes", return_value={}):
                hub = Hub(root)
                def wait(predicate, label):
                    deadline = time.monotonic() + 30
                    while time.monotonic() < deadline:
                        hub.poll()
                        if predicate():
                            return
                        if any(s.status in {"error", "disconnected"} for s in hub.manager.sessions.values()):
                            hub.poll()
                            raise RuntimeError(f"OpenCode failed during {label}: states={[(name, session.status) for name, session in hub.manager.sessions.items()]!r}; notice={hub.notice!r}; lines={[(name, list(lines)) for name, lines in hub.lines.items()]!r}")
                        time.sleep(0.03)
                    raise RuntimeError(f"Timed out during {label}: {[(name, list(lines)) for name, lines in hub.lines.items()]!r}")
                try:
                    if args.select_rust_in_cli:
                        service_path = Path(args.rust_provider_service).resolve(strict=True)
                        if not hub.submit(f'/transport rust "{service_path}"'):
                            raise RuntimeError(hub.notice)
                    if not hub.submit("/agent new opencode one" + (" --terminal" if args.check_terminal else "")):
                        raise RuntimeError(hub.notice)
                    if not hub.submit("/agent new opencode two"):
                        raise RuntimeError(hub.notice)
                    wait(lambda: all(hub.manager.sessions[name].status == "ready" for name in ("one", "two")), "startup")
                    if Simulator.calls:
                        raise RuntimeError("Model was contacted before an explicit prompt")
                    hub.selected = 0
                    if not hub.submit("FIRST_USER_MARKER"):
                        raise RuntimeError(hub.notice)
                    wait(lambda: hub.manager.sessions["one"].status == "ready" and
                         hub.responses.get("one") == "HELLO_FROM_ONE", "first simulated turn")
                    hub.selected = 1
                    if not hub.submit("SECOND_USER_MARKER"):
                        raise RuntimeError(hub.notice)
                    wait(lambda: hub.manager.sessions["two"].status == "ready" and
                         hub.responses.get("two") == "HELLO_FROM_TWO", "second simulated turn")
                    calls = [json.dumps(body) for body in Simulator.calls]
                    first = [body for body in calls if "FIRST_USER_MARKER" in body]
                    second = [body for body in calls if "SECOND_USER_MARKER" in body]
                    if not first or not second or any("SECOND_USER_MARKER" in body for body in first) or \
                       any("FIRST_USER_MARKER" in body or "HELLO_FROM_ONE" in body for body in second):
                        raise RuntimeError("Session prompts were missing or shared without authorization")
                    if not hub.submit("/share one") or hub.share_draft != ("one", "two", "HELLO_FROM_ONE"):
                        raise RuntimeError("Could not stage the first session response")
                    if any("HELLO_FROM_ONE" in body for body in [json.dumps(call) for call in Simulator.calls] if "SECOND_USER_MARKER" in body):
                        raise RuntimeError("Staging a share sent data before confirmation")
                    if not hub.submit("/send-share"):
                        raise RuntimeError(hub.notice)
                    wait(lambda: hub.manager.sessions["two"].status == "ready" and
                         any("SECOND_USER_MARKER" in json.dumps(call) and "HELLO_FROM_ONE" in json.dumps(call) for call in Simulator.calls),
                         "reviewed share")
                    print("Two installed OpenCode sessions kept prompts separate and shared a reviewed response only after confirmation.")
                    if args.check_parallel_permissions:
                        for index, name in enumerate(('one', 'two')):
                            hub.selected = index
                            if not hub.submit(f'PARALLEL_PERMISSION_{name.upper()}'):
                                raise RuntimeError(hub.notice)
                        wait(lambda: all(hub.manager.sessions[name].approvals for name in ('one', 'two')),
                             'concurrent provider permissions')
                        if any(Path(path).exists() for path in Simulator.parallel_markers.values()):
                            raise RuntimeError('A parallel write ran before its permission decision')
                        pending = {}
                        for name in ('one', 'two'):
                            session = hub.manager.sessions[name]
                            with session.lock:
                                requests = list(session.approvals.items())
                                if len(requests) != 1 or requests[0][1].get('method') != 'session/request_permission':
                                    raise RuntimeError('Expected one ACP permission request per session')
                                request_id, request = requests[0]
                                handle = hub._request_handle(name, request_id, request)
                            options = request.get('params', {}).get('options', [])
                            expected_kinds = ('allow_once',) if name == 'one' else ('reject_once', 'reject_always')
                            selection = next((index for index, option in enumerate(options, 1)
                                              if isinstance(option, dict) and option.get('kind') in expected_kinds), None)
                            if selection is None:
                                raise RuntimeError(f'OpenCode did not offer the required option for {name}')
                            pending[name] = (handle, selection)
                        hub.selected = 0
                        if hub.submit(f'/choose {pending["two"][0]} 1'):
                            raise RuntimeError('A different session accepted the other session’s request handle')
                        for index, name in enumerate(('one', 'two')):
                            hub.selected = index
                            handle, selection = pending[name]
                            command = f'/choose {handle} {selection}'
                            if not hub.submit(f'/request {handle}') or not hub.submit(command):
                                raise RuntimeError(hub.notice)
                            other = 'two' if name == 'one' else None
                            if other:
                                wait(lambda: Path(Simulator.parallel_markers['PARALLEL_PERMISSION_ONE']).exists(),
                                     'first explicitly approved write')
                            if other and not hub.manager.sessions[other].approvals:
                                raise RuntimeError('One decision removed the other session’s request')
                            if other and Path(Simulator.parallel_markers['PARALLEL_PERMISSION_TWO']).exists():
                                raise RuntimeError('The other session wrote before its decision')
                        wait(lambda: all(hub.manager.sessions[name].status == 'ready' and
                                         not hub.manager.sessions[name].approvals for name in ('one', 'two')),
                             'concurrent permission decisions')
                        if not Path(Simulator.parallel_markers['PARALLEL_PERMISSION_ONE']).exists() or \
                           Path(Simulator.parallel_markers['PARALLEL_PERMISSION_TWO']).exists():
                            raise RuntimeError('Parallel permission outcomes did not match the explicit choices')
                        if Path(Simulator.parallel_markers['PARALLEL_PERMISSION_ONE']).read_text(encoding='utf-8') != 'temporary permission fixture':
                            raise RuntimeError('Approved write did not contain the simulated request content')
                        print('Two concurrent OpenCode permission requests stayed session-scoped: the approved temporary write ran and the denied write did not.')
                    if args.check_terminal:
                        hub.selected = hub.names().index('one')
                        if not hub.submit('TERMINAL_USER_MARKER'):
                            raise RuntimeError(hub.notice)
                        session = hub.manager.sessions['one']
                        wait(lambda: bool(session.approvals) or session.status == 'ready', 'terminal provider permission')
                        with session.lock:
                            requests = list(session.approvals.items())
                        if len(requests) != 1 or requests[0][1].get('method') != 'session/request_permission':
                            raise RuntimeError('OpenCode did not present the expected provider permission request')
                        request_id, request = requests[0]
                        allow = next((option.get('optionId') for option in request.get('params', {}).get('options', [])
                                      if isinstance(option, dict) and option.get('kind') == 'allow_once'
                                      and isinstance(option.get('optionId'), str) and option.get('optionId')
                                      and not any(c.isspace() for c in option['optionId'])), None)
                        if not allow:
                            raise RuntimeError('OpenCode did not offer a one-time provider permission')
                        with session.lock:
                            handle = hub._request_handle('one', request_id, request)
                        if not hub.submit(f'/request {handle}') or not hub.submit(f'/approve {handle} {allow}'):
                            raise RuntimeError(hub.notice)
                        def terminal_pending():
                            with session.lock:
                                return any(item.get('method') == 'terminal/create' for item in session.approvals.values()) or session.status == 'ready'
                        wait(terminal_pending, 'terminal callback')
                        with session.lock:
                            callbacks = [(key, value) for key, value in session.approvals.items() if value.get('method') == 'terminal/create']
                        if callbacks:
                            request_id, request = callbacks[0]
                            with session.lock:
                                handle = hub._request_handle('one', request_id, request)
                            if not hub.submit(f'/request {handle}') or not hub.submit(f'/approve {handle} deny'):
                                raise RuntimeError(hub.notice)
                            wait(lambda: session.status == 'ready' and not session.busy, 'terminal denial')
                            print('OpenCode requested an ACP terminal; explicit Cof-Ai denial prevented the terminal command.')
                        else:
                            print('OpenCode did not request an ACP terminal callback after its own one-time permission; Cof-Ai terminal routing was not verified.')
                            incomplete = True
                    if args.check_permission:
                        hub.selected = hub.names().index('one')
                        if not hub.submit('PERMISSION_USER_MARKER'):
                            raise RuntimeError(hub.notice)
                        wait(lambda: bool(hub.manager.sessions['one'].approvals) or
                             hub.manager.sessions['one'].status == 'ready', 'permission request')
                        session = hub.manager.sessions['one']
                        with session.lock:
                            approvals = list(session.approvals.items())
                        if len(approvals) != 1:
                            raise RuntimeError('OpenCode did not present exactly one ACP permission request')
                        if Path(Simulator.permission_marker).exists():
                            raise RuntimeError('OpenCode wrote the marker before a user decision')
                        request_id, request = approvals[0]
                        if request.get('method') != 'session/request_permission':
                            raise RuntimeError('OpenCode produced an unexpected request type')
                        options = request.get('params', {}).get('options', [])
                        deny = next((index for index, option in enumerate(options, 1)
                                     if isinstance(option, dict) and option.get('kind') in ('reject_once', 'reject_always')
                                     and isinstance(option.get('optionId'), str) and option.get('optionId')), None)
                        with session.lock:
                            handle = hub._request_handle('one', request_id, request)
                        if not hub.submit(f'/request {handle}'):
                            raise RuntimeError(hub.notice)
                        if deny:
                            kind = options[deny - 1]['kind']
                            summary = str(hub.lines['one'][-1])
                            if f'{deny}: ' not in summary or f'kind={json.dumps(kind)}' not in summary:
                                raise RuntimeError('OpenCode option number or kind was not displayed for review')
                        command = f'/choose {handle} {deny}' if deny else f'/cancel-approval {handle}'
                        if not hub.submit(command):
                            raise RuntimeError(hub.notice)
                        wait(lambda: session.status == 'ready' and not session.busy, 'denied permission')
                        if session.approvals:
                            raise RuntimeError('OpenCode permission request remained pending after the decision')
                        if Path(Simulator.permission_marker).exists():
                            raise RuntimeError('OpenCode wrote the marker after the user rejected the request')
                        print(f'OpenCode requested permission for a temporary write; explicit {"rejection" if deny else "cancellation"} prevented it.')
                    if args.check_live_share:
                        hub.selected = 0
                        if not hub.submit('LIVE_SNAPSHOT_MARKER'):
                            raise RuntimeError(hub.notice)
                        if not Simulator.live_started.wait(15):
                            raise RuntimeError('Partial simulated OpenCode stream did not start')
                        wait(lambda: hub.current_response.get('one') == 'SNAPSHOT_EARLY', 'partial response')
                        if hub.manager.sessions['one'].status != 'running':
                            raise RuntimeError('Partial response source was not running')
                        hub.selected = 1
                        if not hub.submit('/share-live one') or hub.share_draft is None:
                            raise RuntimeError(hub.notice)
                        draft = hub.share_draft
                        if 'Partial response snapshot' not in draft[2] or 'SNAPSHOT_EARLY' not in draft[2] or '_LATE_TEXT' in draft[2]:
                            raise RuntimeError('The staged partial response was not clearly labeled or frozen')
                        if any('SNAPSHOT_EARLY' in json.dumps(call) and 'SECOND_USER_MARKER' in json.dumps(call) for call in Simulator.calls):
                            raise RuntimeError('Staging the partial response sent it without confirmation')
                        Simulator.release_live.set()
                        wait(lambda: hub.manager.sessions['one'].status == 'ready' and
                             hub.responses.get('one') == 'SNAPSHOT_EARLY_LATE_TEXT', 'source completion')
                        if hub.share_draft != draft:
                            raise RuntimeError('The staged partial response changed after review')
                        if not hub.submit('/send-share'):
                            raise RuntimeError(hub.notice)
                        def shared_calls():
                            return [json.dumps(call) for call in Simulator.calls
                                    if 'SECOND_USER_MARKER' in json.dumps(call) and 'SNAPSHOT_EARLY' in json.dumps(call)]
                        wait(lambda: hub.manager.sessions['two'].status == 'ready' and bool(shared_calls()), 'partial share')
                        if any('_LATE_TEXT' in call or 'Partial response snapshot' not in call for call in shared_calls()):
                            raise RuntimeError('The target did not receive the reviewed partial snapshot')
                        print('A labeled partial snapshot stayed frozen after the source continued and was sent only after confirmation.')
                    if args.check_cancel:
                        hub.selected = 0
                        before = len(hub.lines['one'])
                        if not hub.submit("CANCEL_USER_MARKER"):
                            raise RuntimeError(hub.notice)
                        if not Simulator.cancel_started.wait(15):
                            raise RuntimeError("Slow simulated OpenCode stream did not start")
                        if not hub.submit('/cancel'):
                            raise RuntimeError(hub.notice)
                        wait(lambda: hub.manager.sessions['one'].status == 'ready' and
                             not hub.manager.sessions['one'].cancel_in_flight, 'cancelled turn')
                        hub.poll()
                        if not any(line.startswith('[stopped]') for line in list(hub.lines['one'])[before:]):
                            raise RuntimeError('OpenCode did not report the interrupted turn as stopped')
                        Simulator.release_cancel.set()
                        before = len(hub.lines['one'])
                        if not hub.submit('AFTER_CANCEL_MARKER'):
                            raise RuntimeError(hub.notice)
                        wait(lambda: hub.manager.sessions['one'].status == 'ready' and
                             hub.responses.get('one') == 'HELLO_FROM_ONE' and
                             any('AFTER_CANCEL_MARKER' in json.dumps(call) for call in Simulator.calls),
                             'turn after cancellation')
                        if not any(line.startswith('[completed]') for line in list(hub.lines['one'])[before:]):
                            raise RuntimeError('OpenCode did not report the subsequent turn as completed')
                        print('OpenCode reported the cancelled turn as stopped and completed a subsequent turn.')
                    if args.check_resume:
                        hub.selected = hub.names().index('one')
                        session = hub.manager.sessions['one']
                        if session.adapter.capabilities.get('loadSession') is not True:
                            print('OpenCode did not advertise ACP session loading; restoration was not tested.')
                            incomplete = True
                        else:
                            session_id = session.session_id
                            if not hub.submit('/save-session'):
                                raise RuntimeError(hub.notice)
                            if not hub.submit('/agent close'):
                                raise RuntimeError(hub.notice)
                            time.sleep(.5)  # Allow any prior background title request to settle.
                            calls_before = len(Simulator.calls)
                            if not hub.submit('/resume one'):
                                raise RuntimeError(hub.notice)
                            wait(lambda: hub.manager.sessions['one'].status == 'ready', 'session restoration')
                            time.sleep(.5)
                            hub.poll()
                            if hub.manager.sessions['one'].session_id != session_id:
                                raise RuntimeError('OpenCode restored a different session')
                            if len(Simulator.calls) != calls_before:
                                raise RuntimeError('A model request occurred during session restoration')
                            replay = '\n'.join(hub.lines['one'])
                            if '[History]' not in replay or 'FIRST_USER_MARKER' not in replay or 'HELLO_FROM_ONE' not in replay:
                                raise RuntimeError('Expected prior conversation was not shown as history')
                            hub.selected = hub.names().index('one')
                            before = len(hub.lines['one'])
                            if not hub.submit('RESUMED_USER_MARKER'):
                                raise RuntimeError(hub.notice)
                            def resumed_calls():
                                return [json.dumps(call) for call in Simulator.calls if 'RESUMED_USER_MARKER' in json.dumps(call)]
                            wait(lambda: hub.manager.sessions['one'].status == 'ready' and bool(resumed_calls()) and
                                 hub.responses.get('one') == 'HELLO_FROM_ONE', 'resumed turn')
                            if not any(line.startswith('[completed]') for line in list(hub.lines['one'])[before:]):
                                raise RuntimeError('The resumed turn did not report completion')
                            if not any('FIRST_USER_MARKER' in call and 'HELLO_FROM_ONE' in call for call in resumed_calls()):
                                raise RuntimeError('The resumed model request lacked its prior conversation')
                            print('OpenCode restored labeled history without a model request and retained prior context on the next turn.')
                    print("No authenticated service was contacted; live model compatibility remains unverified.")
                finally:
                    hub.close()
    finally:
        Simulator.release_cancel.set()
        Simulator.release_live.set()
        server.shutdown()
        server.server_close()
    return 2 if incomplete else 0


if __name__ == "__main__":
    raise SystemExit(main())
