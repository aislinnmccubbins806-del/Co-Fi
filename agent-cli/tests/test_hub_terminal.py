import os
import tempfile
import unittest
import queue
import sys
from pathlib import Path
from unittest.mock import patch

from companion_cli.hub.terminal import Hub, MAX_DISPLAY_CHUNK_CHARS, MAX_EVENTS_PER_SESSION_PER_POLL, format_command_audit, safe_text


class HubTerminalTests(unittest.TestCase):
    def test_sending_prompt_follows_reply_but_manual_scroll_pauses_it(self):
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.manager import Session
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            session = Session('worker', SimpleNamespace(close=lambda: None), 'codex', status='ready')
            hub.manager.sessions['worker'] = session
            hub.lines['worker'] = deque(f'old line {i}' for i in range(100))
            hub.scroll['worker'] = 30
            try:
                with patch.object(hub.manager, 'send', side_effect=ValueError('busy')):
                    self.assertFalse(hub.submit('rejected'))
                    self.assertEqual(hub.scroll['worker'], 30)
                with patch.object(hub.manager, 'send'):
                    self.assertTrue(hub.submit('new question'))
                self.assertEqual(hub.scroll['worker'], 0)
                session.events.put({'type': 'provider_event', 'message': {
                    'method': 'item/agentMessage/delta', 'params': {'delta': 'fresh answer'}}})
                hub.poll()
                self.assertEqual(hub.scroll['worker'], 0)
                self.assertIn('fresh answer', hub.render())
                hub.scroll_by(10)
                session.events.put({'type': 'provider_event', 'message': {
                    'method': 'item/agentMessage/delta', 'params': {'delta': '\nmore output' * 15}}})
                hub.poll()
                self.assertGreater(hub.scroll['worker'], 0)
                hub.scroll_by(-10**9)
                self.assertEqual(hub.scroll['worker'], 0)
            finally:
                hub.close()

    def test_clear_draft_hint_remains_visible_in_narrow_and_inbox_views(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            try:
                hub.draft = "/provider add retained"
                for width in (40, 80):
                    for inbox in (False, True):
                        hub.inbox_view = inbox
                        with self.subTest(width=width, inbox=inbox), \
                             patch("companion_cli.hub.terminal.shutil.get_terminal_size",
                                   return_value=SimpleNamespace(columns=width, lines=24)):
                            rendered = hub.render()
                            self.assertIn("Ctrl+U clear", rendered)
                            self.assertIn("/back" if inbox else "/help", rendered)
            finally:
                hub.close()

    def test_pending_request_reminder_survives_long_output_and_clears(self):
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.manager import Session
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            session = Session("worker", SimpleNamespace(close=lambda: None), "kiro", status="running")
            hub.manager.sessions["worker"] = session
            hub.lines["worker"] = deque(["long review detail " * 80])
            hub.scroll["worker"] = 0
            try:
                with session.lock:
                    session.approvals["request"] = {"method": "session/request_permission"}
                for width in (40, 80):
                    with self.subTest(width=width), \
                         patch("companion_cli.hub.terminal.shutil.get_terminal_size",
                               return_value=SimpleNamespace(columns=width, lines=20)):
                        self.assertIn("! NEEDS REVIEW: 1 | /requests", hub.render())
                with session.lock:
                    session.approvals.clear()
                with patch("companion_cli.hub.terminal.shutil.get_terminal_size",
                           return_value=SimpleNamespace(columns=40, lines=20)):
                    self.assertNotIn("! NEEDS REVIEW", hub.render())
            finally:
                hub.close()

    def test_pending_reminder_does_not_shift_scrolled_conversation(self):
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.manager import Session
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            session = Session("worker", SimpleNamespace(close=lambda: None), "kiro", status="running")
            hub.manager.sessions["worker"] = session
            hub.lines["worker"] = deque(f"scroll-entry-{i}" for i in range(60))
            hub.scroll["worker"] = 10
            try:
                for size in (SimpleNamespace(columns=40, lines=20), SimpleNamespace(columns=80, lines=24)):
                    with self.subTest(width=size.columns), \
                         patch("companion_cli.hub.terminal.shutil.get_terminal_size", return_value=size):
                        before = [line for line in hub.render().splitlines() if "scroll-entry-" in line]
                        with session.lock:
                            session.approvals["request"] = {"method": "session/request_permission"}
                        during = [line for line in hub.render().splitlines() if "scroll-entry-" in line]
                        with session.lock:
                            session.approvals.clear()
                        after = [line for line in hub.render().splitlines() if "scroll-entry-" in line]
                        self.assertTrue(before)
                        self.assertEqual(before, during)
                        self.assertEqual(before, after)
            finally:
                hub.close()

    def test_clear_only_removes_selected_display_and_preserves_staged_data(self):
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.manager import Session
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            for name in ("one", "two"):
                hub.manager.sessions[name] = Session(name, SimpleNamespace(close=lambda: None), "kiro", status="ready")
                hub.lines[name] = deque([name + "-display-secret"])
                hub.scroll[name] = 0
            hub.responses["one"] = "stored response"
            hub.current_response["one"] = ""
            hub.share_draft = ("two", "one", "staged content")
            try:
                self.assertIn("one-display-secret", str(hub._wrapped_body(80)))
                self.assertTrue(hub.submit("/clear"))
                self.assertEqual(list(hub.lines["one"]), [])
                self.assertIn("two-display-secret", hub.lines["two"])
                self.assertNotIn("one-display-secret", str(hub._wrap_cache))
                self.assertEqual(hub.responses["one"], "stored response")
                self.assertEqual(hub.share_draft, ("two", "one", "staged content"))
                self.assertTrue(hub.submit("/share-review"))
                self.assertIn("staged content", str(hub.lines["one"]))
            finally:
                hub.close()

    def test_transport_selection_only_affects_new_sessions(self):
        import os
        from companion_cli.hub.manager import Session
        from companion_cli.hub.providers import Provider
        from companion_cli.hub.rust_provider_transport import RustProviderTransport
        from companion_cli.hub.transport import JsonRpcProcess
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            provider = Provider("fixture", sys.executable, "acp", ("-u",))
            def add(name, factory, provider):
                hub.manager.sessions[name] = Session(name, factory(), provider, status="ready")
            try:
                with patch.dict(os.environ, {"COFAI_EXPERIMENTAL_RUST_PROVIDER_SERVICE": sys.executable}), \
                     patch("companion_cli.hub.terminal.load_providers", return_value={"fixture": provider}), \
                     patch("companion_cli.hub.terminal.load_provider_homes", return_value={}), \
                     patch.object(hub.manager, "add", side_effect=add):
                    self.assertTrue(hub.submit("/transport python"))
                    hub.add("fixture", "first")
                    first = hub.manager.sessions["first"].adapter.transport
                    self.assertIsInstance(first, JsonRpcProcess)
                    self.assertTrue(hub.submit(f'/transport rust "{sys.executable}"'))
                    hub.add("fixture", "second")
                    second = hub.manager.sessions["second"].adapter.transport
                    self.assertIsInstance(second, RustProviderTransport)
                    self.assertIs(hub.manager.sessions["first"].adapter.transport, first)
                    self.assertTrue(hub.submit("/transport"))
                    self.assertIn("first: python", hub.lines["second"][-1])
                    self.assertIn("second: rust (experimental)", hub.lines["second"][-1])
                    self.assertFalse(hub.submit("/transport rust missing-service.exe"))
                    self.assertEqual(hub._provider_transport, "rust")
                    self.assertTrue(hub.submit("/transport environment"))
                    hub.add("fixture", "third")
                    self.assertIsInstance(hub.manager.sessions["third"].adapter.transport, RustProviderTransport)
                    self.assertIs(hub.manager.sessions["second"].adapter.transport, second)
                    self.assertTrue(hub.submit("/agent close"))
                    self.assertNotIn("third", hub.session_transports)
            finally:
                hub.close()

    def test_explicit_transport_selection_applies_to_codex_and_claude(self):
        import os
        from companion_cli.hub.claude import ClaudeSession
        from companion_cli.hub.codex import CodexSession
        from companion_cli.hub.rust_claude_transport import RustClaudeStreamProcess
        from companion_cli.hub.rust_provider_transport import RustProviderTransport
        from companion_cli.hub.transport import JsonRpcProcess
        with tempfile.TemporaryDirectory() as directory, \
             patch.dict(os.environ, {"COFAI_EXPERIMENTAL_RUST_PROVIDER_SERVICE": sys.executable}):
            root = Path(directory)
            for session_type, rust_type in ((CodexSession, RustProviderTransport), (ClaudeSession, RustClaudeStreamProcess)):
                with self.subTest(session_type=session_type.__name__):
                    python = session_type(sys.executable, root, transport="python")
                    rust = session_type(sys.executable, root, transport="rust", rust_service=Path(sys.executable))
                    try:
                        self.assertIsInstance(python.transport, JsonRpcProcess)
                        self.assertIsInstance(rust.transport, rust_type)
                    finally:
                        python.close()
                        rust.close()

    def test_role_preflight_keeps_transport_selected_at_submission(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            try:
                with patch.object(hub, "add") as add, patch.object(hub, "_role_action") as role:
                    self.assertTrue(hub.submit(f'/transport rust "{sys.executable}"'))
                    self.assertTrue(hub.submit("/agent new kiro worker --role engineer"))
                    callback = role.call_args.kwargs["after_lookup"]
                    self.assertTrue(hub.submit("/transport python"))
                    callback()
                    self.assertEqual(add.call_args.kwargs["provider_transport"], ("rust", Path(sys.executable).resolve()))
            finally:
                hub.close()

    def test_overflow_clears_stale_review_references_without_clearing_another_session(self):
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.manager import Session, SessionManager
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            for name in ("one", "two"):
                session = Session(name, SimpleNamespace(close=lambda: None), "codex", status="ready")
                hub.manager.sessions[name] = session
                hub.lines[name] = deque()
                hub.responses[name] = ""
                hub.current_response[name] = ""
                request = {"id": "question", "params": {"private": f"{name}-secret"}}
                session.approvals["question"] = request
                with session.lock:
                    hub._request_handle(name, "question", request)
                hub._answer_requests[(name, "question")] = request
                hub.answers[(name, "question")] = {"q": f"{name}-answer"}
            try:
                hub.poll()
                self.assertEqual(len(hub._request_handles), 2)
                first = hub.manager.sessions["one"]
                for _ in range(8):
                    if not SessionManager._emit(first, {"type": "provider_event", "message": {"text": "x" * 900_000}}):
                        break
                else:
                    self.fail("Expected session event overflow")
                hub.poll()
                self.assertNotIn(("one", "question"), hub._answer_requests)
                self.assertNotIn(("one", "question"), hub.answers)
                self.assertFalse(any(item[0] == "one" for item in hub._request_handles.values()))
                self.assertIn(("two", "question"), hub._answer_requests)
                self.assertIn(("two", "question"), hub.answers)
                self.assertTrue(any(item[0] == "two" for item in hub._request_handles.values()))
            finally:
                hub.close()

    def test_audit_labels_differentiate_pipe_delivery_from_child_consumption(self):
        event = {"sequence": 4, "action": "input_pipe_written", "origin": "agent", "proposal_id": 8, "command_id": 12,
                 "mode": "ask", "exit_code": None, "input": "do not display"}
        display = format_command_audit(event)
        self.assertIn("child consumption unknown", display)
        self.assertIn("input id: 8", display)
        self.assertIn("command id: 12", display)
        self.assertNotIn("do not display", display)
        self.assertIn("Unrecognized audit event", format_command_audit({"action": "future-action"}))

    def test_command_history_is_bounded_scoped_and_preserves_drafts(self):
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.manager import Session
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            for name in ("one", "two"):
                hub.manager.sessions[name] = Session(name, SimpleNamespace(close=lambda: None), "kiro", status="ready")
                hub.lines[name] = deque()
            try:
                with patch.object(hub.manager, "send") as send:
                    hub.remember_command("one", hub.workspace, "/help")
                    hub.remember_command("one", hub.workspace, "/requests")
                    hub.remember_command("one", hub.workspace, "private prompt")
                    hub.remember_command("one", hub.workspace, "//escaped prompt")
                    hub.draft = "unsent one"
                    hub.navigate_command_history(True)
                    self.assertEqual(hub.draft, "/requests")
                    hub.select_session(1)
                    hub.draft = "unsent two"
                    hub.navigate_command_history(True)
                    self.assertEqual(hub.draft, "unsent two")
                    hub.select_session(0)
                    hub.navigate_command_history(True)
                    self.assertEqual(hub.draft, "/help")
                    hub.navigate_command_history(False)
                    hub.navigate_command_history(False)
                    self.assertEqual(hub.draft, "unsent one")
                    self.assertEqual(list(hub._command_history["one"]), ["/help", "/requests"])
                    for i in range(60):
                        hub.remember_command("one", hub.workspace, f"/help {i}")
                    self.assertEqual(len(hub._command_history["one"]), 50)
                    self.assertEqual(hub._command_history["one"][0], "/help 10")
                    send.assert_not_called()
                self.assertTrue(hub.submit("/agent close"))
                self.assertNotIn("one", hub._command_history)
            finally:
                hub.close()

    def test_input_approval_shows_content_only_on_explicit_review(self):
        from collections import deque
        from types import SimpleNamespace
        from unittest.mock import Mock
        from companion_cli.hub.acp_terminal import InputProposal
        from companion_cli.hub.manager import Session

        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            adapter = SimpleNamespace(terminal_request_cancelled=lambda request: False, close=lambda: None)
            session = Session("engineer", adapter, "kiro", status="ready")
            hub.manager.sessions["engineer"] = session
            hub.lines["engineer"] = deque()
            try:
                coordinator = hub._terminal_coordinator(session)
                session.terminal_coordinator = coordinator
                coordinator.decide = Mock()
                request = {"id": "write", "method": "_kiro/terminal/write",
                           "params": {"sessionId": "s", "terminalId": "1", "input": "fixture-secret\n"}}
                coordinator._input_approval(request, InputProposal(1, "pending", 15), r"fixture-secret\n")
                hub.poll()
                self.assertNotIn("fixture-secret", str(hub.lines["engineer"]))
                self.assertNotIn("fixture-secret", str(hub.activity))
                handle = next(iter(hub._request_handles))
                self.assertTrue(hub.submit(f"/request {handle}"))
                self.assertIn("fixture-secret", str(hub.lines["engineer"]))
                self.assertTrue(hub.submit(f"/approve {handle} allow"))
                coordinator.decide.assert_called_once_with(request, allow=True)
                self.assertNotIn("write", session.approvals)
            finally:
                hub.close()

    def test_maximum_input_review_is_not_truncated_in_scrollback(self):
        import json
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.acp_terminal import InputProposal
        from companion_cli.hub.manager import Session

        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            adapter = SimpleNamespace(terminal_request_cancelled=lambda request: False, close=lambda: None)
            session = Session("engineer", adapter, "kiro", status="ready")
            hub.manager.sessions["engineer"] = session
            hub.lines["engineer"] = deque()
            try:
                coordinator = hub._terminal_coordinator(session)
                request = {"id": "write", "method": "_kiro/terminal/write",
                           "params": {"sessionId": "s", "terminalId": "1", "input": "\x00" * 8192}}
                coordinator._input_approval(request, InputProposal(1, "pending", 8192), r"\x00" * 8192)
                hub.poll()
                handle = next(iter(hub._request_handles))
                self.assertTrue(hub.submit(f"/request {handle}"))
                review = json.loads(hub.lines["engineer"][-1].split(":\n", 1)[1].splitlines()[0])
                self.assertEqual(review["bytes"], 8192)
                self.assertEqual(review["escaped_input"], r"\x00" * 8192)
                self.assertEqual("".join(hub._wrapped_body(80)[-len(hub._wrapped_entries[-1]):]),
                                 hub.lines["engineer"][-1].replace("\n", ""))
            finally:
                hub.close()

    def test_pipe_command_approval_visibly_labels_writable_stdin(self):
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.acp_terminal import TerminalProposal
        from companion_cli.hub.manager import Session

        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            adapter = SimpleNamespace(terminal_request_cancelled=lambda request: False, close=lambda: None)
            session = Session("engineer", adapter, "kiro", status="ready")
            hub.manager.sessions["engineer"] = session
            hub.lines["engineer"] = deque()
            try:
                coordinator = hub._terminal_coordinator(session)
                request = {"id": "create", "method": "terminal/create", "params": {}}
                coordinator._approval(request, TerminalProposal(1, "pending", ("program",), ".", 1024, input_pipe=True))
                hub.poll()
                self.assertTrue(any('"stdin": "writable pipe"' in line for line in hub.lines["engineer"]))
                self.assertIn("create", session.approvals)
            finally:
                hub.close()

    def test_hub_close_waits_for_scheduled_backend_disposal(self):
        import threading
        from types import SimpleNamespace

        entered, release, finished = threading.Event(), threading.Event(), threading.Event()
        class Backend:
            def close(self):
                entered.set()
                release.wait(5)
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            session = SimpleNamespace()
            hub._command_backends["reviewer"] = (session, Backend())
            hub._schedule_backend_disposal("reviewer", session)
            self.assertTrue(entered.wait(2))
            worker = threading.Thread(target=lambda: (hub.close(), finished.set()))
            worker.start()
            try:
                self.assertFalse(finished.wait(0.1))
            finally:
                release.set()
                worker.join(3)
            self.assertTrue(finished.is_set())

    def test_provider_disconnect_disposes_backend_without_ui_polling(self):
        import threading
        import time
        from collections import deque

        backend_closed = threading.Event()
        class Backend:
            def __init__(self, executable, workspace):
                pass
            def start(self):
                pass
            def open_session(self, name):
                pass
            def close(self):
                backend_closed.set()

        class Adapter:
            def __init__(self):
                self.events = queue.Queue()
            def start(self):
                return "session"
            def next_event(self, timeout):
                return self.events.get(timeout=timeout)
            def close(self):
                pass

        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), command_backend_executable=Path(sys.executable))
            adapter = Adapter()
            session = hub.manager.add("reviewer", lambda: adapter, provider="kiro")
            hub.lines["reviewer"] = deque()
            try:
                deadline = time.monotonic() + 2
                while session.status != "ready" and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertEqual(session.status, "ready")
                with patch("companion_cli.hub.terminal.RustCommandBackend", Backend):
                    hub._get_command_backend("reviewer", session)
                    adapter.events.put({"method": "cofai/transport_closed", "params": {"reason": "test"}})
                    self.assertTrue(backend_closed.wait(3))
                    self.assertNotIn("reviewer", hub._command_backends)
                    self.assertEqual(session.status, "disconnected")
            finally:
                hub.close()

    def test_disconnect_during_backend_start_closes_it_without_applying_policy(self):
        import threading
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.manager import Session

        entered, release, closed = threading.Event(), threading.Event(), threading.Event()
        calls = []
        class SlowBackend:
            def __init__(self, executable, workspace):
                pass
            def start(self):
                entered.set()
                if not release.wait(3):
                    raise RuntimeError("test timeout")
            def open_session(self, name):
                pass
            def set_permissions_when_idle(self, name, mode):
                calls.append((name, mode))
                return {"mode": mode}
            def close(self):
                closed.set()

        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), command_backend_executable=Path(sys.executable))
            session = Session("reviewer", SimpleNamespace(close=lambda: None), "kiro", status="ready")
            hub.manager.sessions["reviewer"] = session
            hub.lines["reviewer"] = deque()
            try:
                with patch("companion_cli.hub.terminal.RustCommandBackend", SlowBackend):
                    self.assertTrue(hub.submit("/agent permissions automatic"))
                    self.assertTrue(entered.wait(2))
                    session.status = "disconnected"
                    session.events.put({"type": "disconnected", "reason": "test"})
                    hub.poll()
                    release.set()
                    self.assertTrue(closed.wait(3))
                    self.assertFalse(calls)
                    self.assertNotIn("reviewer", hub._command_backends)
            finally:
                release.set()
                hub.close()

    def test_slow_command_backend_does_not_block_another_agents_settings(self):
        import threading
        import time
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.manager import Session

        slow_entered = threading.Event()
        release_slow = threading.Event()

        class Backend:
            def __init__(self, executable, workspace):
                pass
            def start(self):
                if threading.current_thread().name.startswith("one-"):
                    slow_entered.set()
                    if not release_slow.wait(3):
                        raise RuntimeError("test timeout")
            def open_session(self, name):
                pass
            def permissions(self, name):
                return {"mode": "ask"}
            def close(self):
                pass

        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), command_backend_executable=Path(sys.executable))
            for name in ("one", "two"):
                session = Session(name, SimpleNamespace(close=lambda: None), "kiro")
                session.status = "ready"
                hub.manager.sessions[name] = session
                hub.lines[name] = deque()
            try:
                with patch("companion_cli.hub.terminal.RustCommandBackend", Backend):
                    self.assertTrue(hub.submit("/agent permissions"))
                    self.assertTrue(slow_entered.wait(2))
                    hub.selected = 1
                    self.assertTrue(hub.submit("/agent permissions"))
                    deadline = time.monotonic() + 2
                    while "two" in hub._command_pending and time.monotonic() < deadline:
                        hub.poll()
                        time.sleep(0.01)
                    self.assertNotIn("two", hub._command_pending)
                    self.assertTrue(any("permission] ask" in line for line in hub.lines["two"]))
            finally:
                release_slow.set()
                hub.close()

    def test_closing_agent_during_backend_start_does_not_apply_stale_policy(self):
        import threading
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.manager import Session

        entered = threading.Event()
        release = threading.Event()
        closed = threading.Event()
        calls = []

        class SlowBackend:
            def __init__(self, executable, workspace):
                pass
            def start(self):
                entered.set()
                if not release.wait(3):
                    raise RuntimeError("test timeout")
            def open_session(self, name):
                calls.append(("open", name))
            def set_permissions_when_idle(self, name, mode):
                calls.append(("set", name, mode))
                return {"mode": mode}
            def close(self):
                closed.set()

        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), command_backend_executable=Path(sys.executable))
            session = Session("reviewer", SimpleNamespace(close=lambda: None), "kiro")
            session.status = "ready"
            hub.manager.sessions["reviewer"] = session
            hub.lines["reviewer"] = deque()
            try:
                with patch("companion_cli.hub.terminal.RustCommandBackend", SlowBackend):
                    self.assertTrue(hub.submit("/agent permissions automatic"))
                    self.assertTrue(entered.wait(2))
                    self.assertTrue(hub.submit("/agent close"))
                    release.set()
                    self.assertTrue(closed.wait(3))
                    hub.poll()
                self.assertNotIn(("set", "reviewer", "automatic"), calls)
                self.assertNotIn("reviewer", hub.manager.sessions)
            finally:
                release.set()
                hub.close()

    def test_hub_close_waits_for_inflight_backend_startup_cleanup(self):
        import threading
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.manager import Session
        entered, release, closed, finished = (threading.Event() for _ in range(4))
        calls = []
        class SlowBackend:
            def __init__(self, executable, workspace): pass
            def start(self):
                entered.set()
                if not release.wait(5): raise RuntimeError('test timeout')
            def open_session(self, name): calls.append(('open', name))
            def set_permissions_when_idle(self, name, mode): calls.append((name, mode))
            def close(self): closed.set()
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), command_backend_executable=Path(sys.executable))
            session = Session('reviewer', SimpleNamespace(close=lambda: None), 'kiro', status='ready')
            hub.manager.sessions['reviewer'] = session
            hub.lines['reviewer'] = deque()
            try:
                with patch('companion_cli.hub.terminal.RustCommandBackend', SlowBackend):
                    self.assertTrue(hub.submit('/agent permissions automatic'))
                    self.assertTrue(entered.wait(2))
                    closer = threading.Thread(target=lambda: (hub.close(), finished.set()))
                    closer.start()
                    self.assertFalse(finished.wait(.2))
                    release.set()
                    closer.join(4)
                    self.assertTrue(finished.is_set())
                    self.assertTrue(closed.is_set())
                    self.assertEqual(calls, [])
                    self.assertEqual(hub._command_backend_starts, 0)
            finally:
                release.set()
                hub.close()

    def test_hub_close_remains_bounded_if_backend_startup_stalls(self):
        import threading
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.manager import Session
        entered, release, closed = (threading.Event() for _ in range(3))
        class SlowBackend:
            def __init__(self, executable, workspace): pass
            def start(self):
                entered.set()
                if not release.wait(10): raise RuntimeError('test timeout')
            def open_session(self, name): pass
            def close(self): closed.set()
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), command_backend_executable=Path(sys.executable))
            session = Session('reviewer', SimpleNamespace(close=lambda: None), 'kiro', status='ready')
            hub.manager.sessions['reviewer'] = session
            hub.lines['reviewer'] = deque()
            try:
                with patch('companion_cli.hub.terminal.RustCommandBackend', SlowBackend):
                    self.assertTrue(hub.submit('/agent permissions'))
                    self.assertTrue(entered.wait(2))
                    closer = threading.Thread(target=hub.close)
                    closer.start()
                    closer.join(4)
                    self.assertFalse(closer.is_alive(), 'a stalled backend blocked hub shutdown')
                    release.set()
                    self.assertTrue(closed.wait(3))
            finally:
                release.set()
                hub.close()

    def test_claude_launch_requires_explicit_workspace_trust(self):
        from types import SimpleNamespace
        from companion_cli.hub.providers import Provider
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            provider = Provider("claude", sys.executable, "claude")
            def capture(name, factory, provider):
                hub.manager.sessions[name] = SimpleNamespace(status="starting", events=queue.Queue())
            with patch("companion_cli.hub.terminal.load_providers", return_value={"claude": provider}), patch.object(hub.manager, "add", side_effect=capture) as add:
                self.assertFalse(hub.submit("/agent new claude"))
                self.assertIn("skips workspace trust", hub.notice)
                add.assert_not_called()
                self.assertTrue(hub.submit("/agent new claude reviewer --trust-workspace"))
                self.assertEqual(add.call_args.kwargs["provider"], "claude")

    def test_claude_resume_requires_explicit_workspace_trust(self):
        from types import SimpleNamespace
        from companion_cli.hub.providers import Provider
        from companion_cli.hub.session_store import SessionStore
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hub = Hub(root)
            hub.store = SessionStore(root, data_dir=root / "metadata")
            hub.store.save("reviewer", "claude", "12345678-1234-4234-8234-123456789abc")
            provider = Provider("claude", sys.executable, "claude")
            with patch("companion_cli.hub.terminal.load_providers", return_value={"claude": provider}), patch.object(hub.manager, "add") as add:
                self.assertFalse(hub.submit("/resume reviewer"))
                self.assertIn("skips workspace trust", hub.notice)
                add.assert_not_called()
                add.side_effect = lambda name, factory, provider: hub.manager.sessions.update({name: SimpleNamespace(status="starting", events=queue.Queue())})
                self.assertTrue(hub.submit("/resume reviewer --trust-workspace"))
                self.assertEqual(add.call_args.kwargs["provider"], "claude")

    def test_resume_flags_are_explicit_and_do_not_send_role_instructions(self):
        from companion_cli.hub.session_store import SessionStore
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hub = Hub(root)
            hub.store = SessionStore(root, data_dir=root / "metadata")
            hub.store.save("reviewer", "kiro", "saved-id")
            try:
                with patch.object(hub, "add") as add, patch.object(hub, "_role_action") as role, \
                     patch.object(hub.manager, "send") as send:
                    self.assertTrue(hub.submit("/resume reviewer --role scout --terminal"), hub.notice)
                    role.assert_called_once()
                    self.assertEqual(role.call_args.args, ("preflight", ("scout",)))
                    callback = role.call_args.kwargs["after_lookup"]
                    add.assert_not_called()
                    role.reset_mock()
                    callback()
                    add.assert_called_once_with("kiro", "reviewer", resume_id="saved-id", terminal_enabled=True,
                                                provider_transport=(hub._provider_transport, hub._provider_service))
                    role.assert_called_once_with("prepare", ("scout",))
                    send.assert_not_called()
                    add.reset_mock()
                    role.reset_mock()
                    self.assertTrue(hub.submit("/resume reviewer --terminal-input"), hub.notice)
                    add.assert_called_once_with("kiro", "reviewer", resume_id="saved-id", terminal_enabled=True, terminal_input=True)
                    add.reset_mock()
                    for invalid in ("/resume reviewer --terminal --terminal", "/resume reviewer --role",
                                    "/resume reviewer --role x --role y", "/resume reviewer --other",
                                    "/resume reviewer --terminal-input --terminal-input",
                                    "/resume reviewer --role --terminal scout",
                                    "/resume reviewer --role --terminal-input scout",
                                    "/resume reviewer --role --trust-workspace scout",
                                    '/resume reviewer --role ""'):
                        self.assertFalse(hub.submit(invalid), invalid)
                    add.assert_not_called()
                    role.assert_not_called()
                    send.assert_not_called()
            finally:
                hub.close()

    def test_claude_startup_model_is_passed_to_provider(self):
        from types import SimpleNamespace
        from companion_cli.hub.providers import Provider
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            provider = Provider("claude", sys.executable, "claude")
            launched = []
            def capture(name, factory, provider):
                launched.append(factory())
                hub.manager.sessions[name] = SimpleNamespace(status="starting", events=queue.Queue())
            with patch("companion_cli.hub.terminal.load_providers", return_value={"claude": provider}), patch.object(hub.manager, "add", side_effect=capture):
                self.assertTrue(hub.submit("/agent new claude reviewer --model sample --trust-workspace"))
                argv = launched[0].transport.argv
                self.assertEqual(argv[argv.index("--model") + 1], "sample")

    def test_claude_permission_choices_are_visible(self):
        from collections import deque
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            hub.manager.sessions["worker"] = SimpleNamespace(status="running", events=queue.Queue())
            hub.lines["worker"] = deque()
            hub.manager.sessions["worker"].events.put({"type": "provider_event", "message": {
                "id": "p1", "method": "cofai/claude_permission", "params": {"tool_name": "Read", "input": {}}}})
            hub.poll()
            self.assertIn("[Claude choices] allow, deny", hub.lines["worker"])


    def test_claude_session_id_cannot_be_saved_before_provider_confirms(self):
        from collections import deque
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            adapter = SimpleNamespace(session_confirmed=False)
            hub.manager.sessions["claude"] = SimpleNamespace(status="ready", provider="claude", adapter=adapter,
                                                              session_id="id", events=queue.Queue())
            hub.lines["claude"] = deque()
            hub.session_providers["claude"] = "claude"
            with patch.object(hub.store, "save") as save:
                self.assertFalse(hub.submit("/save-session"))
                save.assert_not_called()
                adapter.session_confirmed = True
                self.assertTrue(hub.submit("/save-session"))
                save.assert_called_once_with("claude", "claude", "id")

    def test_detected_unconfigured_cli_is_not_reported_as_a_ready_provider(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            found = [{"name": "claude", "path": "C:/tools/claude.exe", "available": True}]
            with patch("companion_cli.hub.terminal.load_providers", return_value={}), patch("companion_cli.hub.terminal.detected_clis", return_value=found), patch.object(hub.manager, "add") as add:
                self.assertTrue(hub.submit("/providers"))
                self.assertIn("claude - C:/tools/claude.exe [detected only; protocol compatibility not checked]", hub.system_lines[-1])
                self.assertFalse(hub.submit("/agent new claude"))
                add.assert_not_called()

    @unittest.skipUnless(sys.platform == "win32", "Windows user-local executable discovery")
    def test_user_local_claude_is_detected_without_starting_it(self):
        from companion_cli.hub.terminal import detected_clis
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            executable = root / ".local" / "bin" / "claude.exe"
            executable.parent.mkdir(parents=True)
            executable.touch()
            found = [{"name": "claude", "path": None, "available": False}]
            with patch.dict("os.environ", {"USERPROFILE": str(root)}), patch("companion_cli.hub.terminal.discover_providers", return_value=found):
                self.assertEqual(detected_clis()[0]["path"], str(executable))
                self.assertTrue(found[0]["available"])

    def test_codex_approval_displays_only_supported_decisions(self):
        from collections import deque
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            hub.manager.sessions["worker"] = SimpleNamespace(status="running", events=queue.Queue())
            hub.lines["worker"] = deque()
            for request_id, params in ((1, {}), (2, {"availableDecisions": ["decline", "acceptForSession"]})):
                hub.manager.sessions["worker"].events.put({"type": "provider_event", "message": {
                    "id": request_id, "method": "item/commandExecution/requestApproval", "params": params}})
            hub.poll()
            self.assertIn("[Codex choices] accept, decline, cancel", hub.lines["worker"])
            self.assertIn("[Codex choices] decline", hub.lines["worker"])
            self.assertNotIn("[Codex choices] decline, acceptForSession", hub.lines["worker"])

    def test_acp_approval_summarizes_only_offered_option_ids(self):
        from collections import deque
        from types import SimpleNamespace
        from threading import RLock
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            request = {'id': 7, 'method': 'session/request_permission', 'params': {
                'options': [{'optionId': 'allow_once', 'name': 'Allow once', 'kind': 'allow_once'},
                            {'optionId': 'deny now', 'name': 'Deny', 'kind': 'reject_once'}]}}
            session = SimpleNamespace(status='running', events=queue.Queue(), lock=RLock(), approvals={7: request})
            hub.manager.sessions['worker'] = session
            hub.lines['worker'] = deque()
            session.events.put({'type': 'provider_event', 'message': request})
            hub.poll()
            summary = '1: name="Allow once" kind="allow_once" id="allow_once"\n2: name="Deny" kind="reject_once" id="deny now"'
            self.assertIn('[ACP options]\n' + summary, hub.lines['worker'])
            handle = next(iter(hub._request_handles))
            self.assertTrue(hub.submit(f'/request {handle}'))
            self.assertIn('ACP options:\\n' + summary.replace('\n', '\\n'), str(hub.lines['worker']))
            self.assertNotIn('Codex choices', str(hub.lines['worker']))
            self.assertEqual(hub._approval_choices({'method': 'session/request_permission',
                'params': {'options': [{'optionId': 'dup'}, {'optionId': 'dup'}]}}), [])
            self.assertEqual(hub._approval_choices({'method': 'session/request_permission',
                'params': {'options': [{'optionId': '\x1b[2J'}]}}), ['1: id="\\u001b[2J"'])
            self.assertEqual(hub._approval_choices({'method': 'session/request_permission', 'params': {
                'options': [{'optionId': 'id', 'name': '\x1b]52;secret\x07', 'kind': 'k' * 161}]}}),
                ['1: name="\\u001b]52;secret\\u0007" kind=[too long; review request] id="id"'])

    def test_numbered_acp_choice_is_bound_to_the_selected_request(self):
        from collections import deque
        from types import SimpleNamespace
        from unittest.mock import Mock
        from companion_cli.hub.manager import Session
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            strange = 'both " and \' plus \\ and \x1b'
            for name in ('first', 'second'):
                adapter = SimpleNamespace(respond_permission=Mock(), close=lambda: None)
                session = Session(name, adapter, 'kiro', status='running')
                session.approvals[7] = {'id': 7, 'method': 'session/request_permission',
                                        'params': {'options': [{'optionId': 'deny'}, {'optionId': strange}]}}
                hub.manager.sessions[name] = session
                hub.lines[name] = deque()
            try:
                self.assertTrue(hub.submit('/requests'))
                handles = {owner: handle for handle, (owner, _, _) in hub._request_handles.items()}
                self.assertFalse(hub.submit(f"/choose {handles['second']} 2"))
                self.assertFalse(hub.submit(f"/choose {handles['first']} 0"))
                self.assertFalse(hub.submit(f"/choose {handles['first']} 31"))
                hub.manager.sessions['first'].adapter.respond_permission.assert_not_called()
                self.assertTrue(hub.submit(f"/choose {handles['first']} 2"), hub.notice)
                hub.manager.sessions['first'].adapter.respond_permission.assert_called_once_with(7, strange)
                hub.manager.sessions['second'].adapter.respond_permission.assert_not_called()
                self.assertIn(7, hub.manager.sessions['second'].approvals)
                self.assertFalse(hub.submit(f"/choose {handles['first']} 1"))
            finally:
                hub.close()

    def test_startup_model_snapshot_is_labeled_in_terminal(self):
        from collections import deque
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            hub.manager.sessions["worker"] = SimpleNamespace(status="ready", events=queue.Queue())
            hub.lines["worker"] = deque()
            hub.manager.sessions["worker"].events.put({"type": "models", "result": {
                "source": "startup", "current": "m1", "models": [{"id": "m1"}], "has_more": False}})
            hub.poll()
            self.assertIn("[Models supplied at session startup; availability may have changed]", hub.lines["worker"])
            self.assertIn("[Model reported at startup] m1", hub.lines["worker"])
            self.assertIn("[Provider models] m1", hub.lines["worker"])

    def test_malformed_provider_events_do_not_crash_other_sessions(self):
        from collections import deque
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            for name in ("bad", "other"):
                hub.manager.sessions[name] = SimpleNamespace(status="running", events=queue.Queue())
                hub.lines[name] = deque()
                hub.current_response[name] = ""
            for message in ({"method": "session/update", "params": None},
                            {"method": "item/agentMessage/delta", "params": {"delta": None}}):
                hub.manager.sessions["bad"].events.put({"type": "provider_event", "message": message})
            hub.manager.sessions["other"].events.put({"type": "provider_event", "message": {
                "method": "item/agentMessage/delta", "params": {"delta": "still working"}}})
            self.assertTrue(hub.poll())
            self.assertIn("[Ignored malformed provider event]", hub.lines["bad"])
            self.assertIn("[Ignored malformed provider text]", hub.lines["bad"])
            self.assertEqual(hub.current_response["bad"], "")
            self.assertEqual(hub.current_response["other"], "still working")

    def test_provider_request_id_cannot_control_terminal(self):
        from collections import deque
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            hub.manager.sessions["worker"] = SimpleNamespace(status="running", events=queue.Queue())
            hub.lines["worker"] = deque()
            hub.manager.sessions["worker"].events.put({"type": "provider_event", "message": {
                "id": "\x1b]52;c;secret\x07", "method": "session/request_permission", "params": {}}})
            hub.poll()
            self.assertNotIn("\x1b", hub.lines["worker"][-1])
            self.assertNotIn("\x1b]52", hub.render())
            hub.lines["worker"].append("unexpected\x1b]52;c;secret\x07")
            self.assertNotIn("\x1b]52", hub.render())

    def test_requests_lists_pending_items_without_responding(self):
        import threading
        from collections import deque
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            for name, method in (("reviewer", "item/tool/requestUserInput"), ("builder", "session/request_permission")):
                hub.manager.sessions[name] = SimpleNamespace(status="running", events=queue.Queue(), lock=threading.RLock(), approvals={7: {"method": method, "params": {"description": name + " details"}}})
                hub.lines[name] = deque()
                hub.scroll[name] = 0
            with patch.object(hub.manager, "respond_permission") as respond, patch.object(hub.manager, "respond_input") as answer:
                self.assertTrue(hub.submit("/requests"))
                view = hub.lines["reviewer"][-1]
                self.assertIn("reviewer | question | ID 7", view)
                self.assertIn("builder | permission | ID 7", view)
                self.assertTrue(hub.submit("/request 7"))
                self.assertIn("reviewer details", hub.lines["reviewer"][-1])
                self.assertNotIn("builder details", hub.lines["reviewer"][-1])
                self.assertFalse(hub.submit("/request 8"))
                respond.assert_not_called()
                answer.assert_not_called()

    def test_short_request_handles_are_scoped_and_not_reused(self):
        from collections import deque
        from threading import RLock
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            first = {"method": "session/request_permission", "params": {"description": "first"}}
            other = {"method": "session/request_permission", "params": {"description": "other"}}
            for name, request in (("one", first), ("two", other)):
                hub.manager.sessions[name] = SimpleNamespace(status="running", provider="kiro", events=queue.Queue(), lock=RLock(), approvals={"long-provider-id": request})
                hub.lines[name] = deque()
                hub.scroll[name] = 0
            self.assertTrue(hub.submit("/requests"))
            self.assertIn("@1 | one", hub.lines["one"][-1])
            self.assertIn("@2 | two", hub.lines["one"][-1])
            with patch.object(hub.manager, "respond_permission") as respond:
                self.assertFalse(hub.submit("/approve @2 deny"))
                with patch("companion_cli.hub.terminal.shutil.get_terminal_size",
                           return_value=SimpleNamespace(columns=40, lines=20)):
                    self.assertIn("Not pending here; use /requests", hub.render())
                respond.assert_not_called()
                self.assertTrue(hub.submit("/approve @1 deny"))
                respond.assert_called_once_with("one", "long-provider-id", "deny", expected_request=first)
                replacement = {"method": "session/request_permission", "params": {"description": "replacement"}}
                hub.manager.sessions["one"].approvals["long-provider-id"] = replacement
                self.assertFalse(hub.submit("/approve @1 deny"))
                self.assertTrue(hub.submit("/requests"))
                self.assertIn("@3 | one", hub.lines["one"][-1])
                self.assertTrue(hub.submit("/approve @3 deny"))
                respond.assert_called_with("one", "long-provider-id", "deny", expected_request=replacement)

    def test_long_provider_ids_keep_request_handles_visible_and_route_exact_id(self):
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.manager import Session
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            original_id = "id\n" + "x" * 300
            requests = {}
            for name in ("one", "two"):
                request = {"method": "session/request_permission", "params": {"description": name}}
                session = Session(name, SimpleNamespace(close=lambda: None), "kiro", status="running")
                session.approvals[original_id] = request
                hub.manager.sessions[name] = session
                hub.lines[name] = deque()
                hub.scroll[name] = 0
                requests[name] = request
            try:
                with patch("companion_cli.hub.terminal.shutil.get_terminal_size",
                           return_value=SimpleNamespace(columns=40, lines=24)):
                    self.assertTrue(hub.submit("/requests"))
                    text = hub.lines["one"][-1]
                    self.assertIn("@1 | one", text)
                    self.assertIn("@2 | two", text)
                    self.assertIn("id\\n", text)
                    self.assertIn("[truncated]", text)
                    self.assertNotIn(original_id, text)
                    screen = hub.render()
                    self.assertIn("@1 | one", screen)
                    self.assertIn("@2 | two", screen)
                    with patch.object(hub.manager, "respond_permission") as respond:
                        self.assertTrue(hub.submit("/approve @1 deny"))
                        respond.assert_called_once_with("one", original_id, "deny", expected_request=requests["one"])
            finally:
                hub.close()

    def test_short_handle_answers_do_not_transfer_to_reused_provider_id(self):
        from collections import deque
        from threading import RLock
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            first = {"method": "item/tool/requestUserInput", "params": {"questions": [{"id": "q"}]}}
            session = SimpleNamespace(status="running", events=queue.Queue(), lock=RLock(), approvals={"id": first})
            hub.manager.sessions["one"] = session
            hub.lines["one"] = deque()
            hub.scroll["one"] = 0
            self.assertTrue(hub.submit("/requests"))
            self.assertTrue(hub.submit("/answer @1 q first answer"))
            session.approvals["id"] = {"method": "item/tool/requestUserInput", "params": {"questions": [{"id": "q"}]}}
            self.assertFalse(hub.submit("/send-answers id"))
            self.assertFalse(hub.submit("/send-answers @1"))

    def test_custom_acp_provider_uses_exact_registered_startup_arguments(self):
        from types import SimpleNamespace
        from companion_cli.hub.providers import Provider
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            providers = {
                "custom": Provider("custom", sys.executable, "acp"),
                "customargs": Provider("customargs", sys.executable, "acp", ("serve", "--stdio")),
                "kiro": Provider("kiro", sys.executable, "acp", ("acp",), True),
            }
            launched = {}
            def capture(name, factory, provider):
                launched[name] = factory().transport.argv
                hub.manager.sessions[name] = SimpleNamespace(status="starting", events=queue.Queue())
            with patch("companion_cli.hub.terminal.load_providers", return_value=providers), patch.object(hub.manager, "add", side_effect=capture):
                hub.add("custom", "one")
                hub.add("customargs", "two")
                hub.add("kiro", "three")
            self.assertEqual(launched["one"], [sys.executable])
            self.assertEqual(launched["two"], [sys.executable, "serve", "--stdio"])
            self.assertEqual(launched["three"], [sys.executable, "acp"])

    @unittest.skipUnless(sys.platform == 'win32', 'Windows terminal backend')
    def test_terminal_opt_in_explains_provider_tool_permissions_are_separate(self):
        from types import SimpleNamespace
        from companion_cli.hub.providers import Provider
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), command_backend_executable=Path(sys.executable))
            provider = Provider('fixture', sys.executable, 'acp')
            def capture(name, factory, provider, **kwargs):
                hub.manager.sessions[name] = SimpleNamespace(status='starting', events=queue.Queue())
            with patch('companion_cli.hub.terminal.load_providers', return_value={'fixture': provider}), \
                 patch('companion_cli.hub.terminal.load_provider_homes', return_value={}), \
                 patch.object(hub.manager, 'add', side_effect=capture):
                hub.add('fixture', 'one', terminal_enabled=True)
            self.assertTrue(any('callbacks only' in line and 'provider-owned tools' in line for line in hub.lines['one']))

    def test_help_is_scrollable_without_a_session_and_clamps_at_top(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            with patch("companion_cli.hub.terminal.shutil.get_terminal_size", return_value=SimpleNamespace(columns=60, lines=12)):
                self.assertTrue(hub.submit("/help"))
                self.assertIn("\nCommands:\n", hub.render())
                self.assertIn("/agent new", hub.render())
                hub.scroll_by(-1000)
                self.assertIn("/quit", hub.render())
                hub.scroll_by(1000)
                self.assertIn("\nCommands:\n", hub.render())
                self.assertIn("/agent new", hub.render())
                hub.scroll_by(-1000)
                self.assertIn("/quit", hub.render())
                hub.submit("/help")
                self.assertIn("\nCommands:\n", hub.render())

    def test_help_opens_at_start_in_selected_session(self):
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.manager import Session
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            session = Session('worker', SimpleNamespace(close=lambda: None), 'kiro', status='ready')
            hub.manager.sessions['worker'] = session
            hub.lines['worker'] = deque(['Earlier conversation'])
            hub.scroll['worker'] = 0
            try:
                with patch('companion_cli.hub.terminal.shutil.get_terminal_size',
                           return_value=SimpleNamespace(columns=80, lines=24)):
                    self.assertTrue(hub.submit('/help'))
                    self.assertIn('/agent new', hub.render())
                    self.assertIn('Earlier conversation', hub.lines['worker'])
                    hub.scroll_by(-1000)
                    self.assertIn('/quit', hub.render())
            finally:
                hub.close()

    @unittest.skipUnless(os.name == 'nt', 'Windows terminal input')
    def test_main_redraws_after_resize_without_keyboard_or_provider_events(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from companion_cli.hub import terminal
        hub = SimpleNamespace(poll=Mock(return_value=False), render=Mock(return_value='frame'), close=Mock(),
                              resize_scrollback=Mock(), _conversation_shutdown_warning=None)
        sizes = iter([os.terminal_size((80, 24)), os.terminal_size((80, 24)), os.terminal_size((40, 20))])
        def terminal_size(fallback=(80, 24)):
            return next(sizes) if fallback == (100, 30) else os.terminal_size((80, 24))
        with patch('sys.argv', ['cof-ai']), patch('sys.stdin.isatty', return_value=True), \
             patch('sys.stdout.isatty', return_value=True), patch('sys.stdout.write'), patch('sys.stdout.flush'), \
             patch.object(terminal, 'Hub', return_value=hub), patch.object(terminal, '_enable_windows_virtual_terminal', return_value=None), \
             patch.object(terminal.shutil, 'get_terminal_size', side_effect=terminal_size), patch.object(terminal.time, 'sleep'), \
             patch('companion_cli.hub.windows_input.WindowsConsoleInput.try_open', return_value=None), \
             patch('msvcrt.kbhit', side_effect=[False, False, True]), patch('msvcrt.getwch', return_value='\x03'):
            terminal.main()
        self.assertEqual(hub.render.call_count, 2)
        hub.resize_scrollback.assert_called_once_with(os.terminal_size((80, 24)), os.terminal_size((40, 20)))
        hub.close.assert_called_once()

    def test_resize_keeps_scrolled_conversation_near_same_text(self):
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.manager import Session
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            session = Session('worker', SimpleNamespace(close=lambda: None), 'kiro', status='ready')
            hub.manager.sessions['worker'] = session
            hub.lines['worker'] = deque([f'MARKER-{index:02} ' + ('detail ' * 7) for index in range(30)])
            hub.scroll['worker'] = 10
            try:
                old, new = os.terminal_size((80, 24)), os.terminal_size((40, 20))
                with patch('companion_cli.hub.terminal.shutil.get_terminal_size', return_value=old):
                    before = hub.render()
                self.assertIn('MARKER-05', before)
                hub.resize_scrollback(old, new)
                with patch('companion_cli.hub.terminal.shutil.get_terminal_size', return_value=new):
                    self.assertIn('MARKER-05', hub.render())
                hub.resize_scrollback(new, old)
                with patch('companion_cli.hub.terminal.shutil.get_terminal_size', return_value=old):
                    self.assertIn('MARKER-05', hub.render())
                hub.scroll['worker'] = 0
                hub.resize_scrollback(old, new)
                self.assertEqual(hub.scroll['worker'], 0)
            finally:
                hub.close()

    def test_resize_keeps_scrolled_activity_trail_near_same_entry(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            hub.inbox_view = True
            hub.activity.extend(f'EVENT-{index:02} ' + ('detail ' * 7) for index in range(20))
            hub.inbox_scroll = 5
            old, new = os.terminal_size((80, 24)), os.terminal_size((40, 20))
            try:
                with patch('companion_cli.hub.terminal.shutil.get_terminal_size', return_value=old):
                    before = hub.render()
                marker = next(f'EVENT-{index:02}' for index in range(20) if f'EVENT-{index:02}' in before)
                hub.resize_scrollback(old, new)
                with patch('companion_cli.hub.terminal.shutil.get_terminal_size', return_value=new):
                    self.assertIn(marker, hub.render())
                hub.resize_scrollback(new, old)
                with patch('companion_cli.hub.terminal.shutil.get_terminal_size', return_value=old):
                    self.assertIn(marker, hub.render())
                hub.inbox_scroll = 0
                hub.resize_scrollback(old, new)
                self.assertEqual(hub.inbox_scroll, 0)
            finally:
                hub.close()

    def test_activity_trail_stays_scrolled_when_new_event_arrives(self):
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.manager import Session
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            session = Session('worker', SimpleNamespace(close=lambda: None), 'kiro', status='ready')
            hub.manager.sessions['worker'] = session
            hub.lines['worker'] = deque()
            hub.responses['worker'] = ''
            hub.current_response['worker'] = ''
            hub.scroll['worker'] = 0
            hub.inbox_view = True
            hub.activity.extend(f'EVENT-{index:02} ' + ('detail ' * 7) for index in range(20))
            hub.inbox_scroll = 2
            try:
                with patch('companion_cli.hub.terminal.shutil.get_terminal_size',
                           return_value=os.terminal_size((80, 24))):
                    before = hub.render()
                    marker = 'EVENT-03'
                    self.assertIn(marker, before)
                    session.events.put({'type': 'completed'})
                    hub.poll()
                    after = hub.render()
                    self.assertIn(marker, after)
                    self.assertEqual(next(i for i, line in enumerate(before.splitlines()) if marker in line),
                                     next(i for i, line in enumerate(after.splitlines()) if marker in line))
                    hub.scroll_by(-10000)
                    self.assertIn('worker: turn completed', hub.render())
                    self.assertEqual(hub.inbox_scroll, 0)
            finally:
                hub.close()

    def test_activity_trail_keeps_session_position_when_status_changes(self):
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.manager import Session
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            for index in range(20):
                name = f'agent{index:02}-' + ('x' * 20)
                hub.manager.sessions[name] = Session(name, SimpleNamespace(close=lambda: None), 'kiro', status='ready')
                hub.lines[name] = deque()
                hub.scroll[name] = 0
            hub.inbox_view = True
            try:
                with patch('companion_cli.hub.terminal.shutil.get_terminal_size',
                           return_value=os.terminal_size((40, 20))):
                    target = 'agent03-' + ('x' * 20)
                    items = hub._inbox_items()
                    counts = [hub._entry_rows(text, 39) for _, text in items]
                    index = next(i for i, (key, _) in enumerate(items) if key == ('session', target))
                    available = hub._layout(40, 20)[2]
                    hub.inbox_scroll = sum(counts) - available - sum(counts[:index])
                    before = hub.render()
                    row_before = next(i for i, line in enumerate(before.splitlines()) if target in line)
                    session = hub.manager.sessions[target]
                    session.status = 'disconnected'  # State can change before its UI event is drained.
                    session.events.put({'type': 'provider_event', 'message': {'method': 'unknown'}})
                    hub.poll()
                    after = hub.render()
                    row_after = next(i for i, line in enumerate(after.splitlines()) if target in line)
                    self.assertEqual(row_after, row_before)
            finally:
                hub.close()

    def test_identical_activity_occurrences_have_distinct_anchors(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            hub.inbox_view = True
            hub.activity.extend(['repeated event'] * 20)
            hub.inbox_scroll = 6
            try:
                with patch('companion_cli.hub.terminal.shutil.get_terminal_size',
                           return_value=os.terminal_size((80, 24))):
                    hub.render()
                    anchor = hub._capture_inbox_anchor()
                    self.assertEqual(anchor[1][anchor[2]][1], '  | repeated event')
                    old_key = anchor[1][anchor[2]][0]
                    hub.activity.append('repeated event')
                    self.assertNotIn(old_key, [key for key, _ in hub._inbox_items()])
                    hub._restore_inbox_anchor(anchor)
                    available = hub._layout(80, 24)[2]
                    self.assertEqual(hub.inbox_scroll, max(0, len(hub._inbox_body(80)) - available))
            finally:
                hub.close()

    def test_long_request_opens_at_start_and_remains_scrollable(self):
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.manager import Session
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            session = Session('worker', SimpleNamespace(close=lambda: None), 'kiro', status='ready')
            session.approvals['request-id'] = {'method': 'session/request_permission', 'params': {
                'description': 'BEGIN ' + ('detail ' * 180) + ' END',
                'options': [{'optionId': 'deny', 'name': 'Deny', 'kind': 'reject_once'}]}}
            hub.manager.sessions['worker'] = session
            hub.lines['worker'] = deque(['Earlier conversation'])
            hub.scroll['worker'] = 0
            try:
                with patch('companion_cli.hub.terminal.shutil.get_terminal_size',
                           return_value=SimpleNamespace(columns=40, lines=12)):
                    self.assertTrue(hub.submit('/request request-id'), hub.notice)
                    first_page = hub.render()
                    self.assertIn('REVIEW @1 | worker', first_page)
                    self.assertIn('BEGIN', first_page)
                    self.assertNotIn(' END', first_page)
                    pages = [first_page]
                    for _ in range(20):
                        hub.scroll_by(-5)
                        pages.append(hub.render())
                    self.assertIn(' END', '\n'.join(pages))
                    self.assertIn('Deny', pages[-1])
                    self.assertIn('Earlier conversation', hub.lines['worker'])
                    self.assertIn('request-id', session.approvals)
            finally:
                hub.close()

    def test_long_share_and_role_reviews_start_at_the_beginning(self):
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.manager import Session
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            for name in ('source', 'target'):
                hub.manager.sessions[name] = Session(name, SimpleNamespace(close=lambda: None), 'kiro', status='ready')
                hub.lines[name] = deque()
                hub.responses[name] = ''
                hub.current_response[name] = ''
                hub.scroll[name] = 0
            hub.selected = 1
            hub.responses['source'] = 'FIRST ' + ('detail ' * 100) + ' LAST'
            try:
                with patch('companion_cli.hub.terminal.shutil.get_terminal_size',
                           return_value=SimpleNamespace(columns=40, lines=12)), patch.object(hub.manager, 'send') as send:
                    self.assertTrue(hub.submit('/share source'))
                    self.assertIn('[Proposed share', hub.render())
                    self.assertNotIn(' LAST', hub.render())
                    self.assertTrue(hub.submit('/share-review'))
                    self.assertIn('[Staged share', hub.render())
                    self.assertTrue(hub.submit('/discard-share'))
                    hub._role_draft = ('target', hub.manager.sessions['target'], 'engineer',
                                       'Role: Engineer\n' + ('detail ' * 100) + ' END', 'ask')
                    self.assertTrue(hub.submit('/role review'))
                    self.assertIn('[Staged role', hub.render())
                    pages = [hub.render()]
                    while hub.scroll['target']:
                        hub.scroll_by(-5)
                        pages.append(hub.render())
                    self.assertIn(' END', '\n'.join(pages))
                    self.assertIsNotNone(hub._role_draft)
                    send.assert_not_called()
            finally:
                hub.close()

    def test_wrapped_scrollback_is_reused_until_content_or_width_changes(self):
        from collections import deque
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            hub.manager.sessions["one"] = SimpleNamespace(status="ready", events=queue.Queue())
            hub.lines["one"] = deque(["long conversation text"])
            with patch("companion_cli.hub.terminal.textwrap.wrap", wraps=__import__("textwrap").wrap) as wrap:
                first = hub._wrapped_body(40)
                calls = wrap.call_count
                self.assertIs(hub._wrapped_body(40), first)
                self.assertEqual(wrap.call_count, calls)
                hub.lines["one"].append("new message")
                hub._wrapped_body(40)
                self.assertEqual(wrap.call_count, calls + 1)
                calls = wrap.call_count
                hub._wrapped_body(50)
                self.assertGreater(wrap.call_count, calls)

    def test_streamed_updates_and_scrollback_eviction_reuse_unchanged_entries(self):
        from collections import deque
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            hub.manager.sessions["one"] = SimpleNamespace(status="ready", events=queue.Queue())
            hub.lines["one"] = deque(["first", "second", "third"], maxlen=3)
            with patch("companion_cli.hub.terminal.textwrap.wrap", wraps=__import__("textwrap").wrap) as wrap:
                hub._wrapped_body(40)
                calls = wrap.call_count
                hub.lines["one"][-1] += " updated"
                self.assertEqual(hub._wrapped_body(40), ["first", "second", "third updated"])
                self.assertEqual(wrap.call_count, calls + 1)
                calls = wrap.call_count
                hub.lines["one"].append("fourth")
                self.assertEqual(hub._wrapped_body(40), ["second", "third updated", "fourth"])
                self.assertEqual(wrap.call_count, calls + 1)

    def test_model_result_updates_only_the_selected_sessions_waiting_notice(self):
        from collections import deque
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            for name in ("one", "two"):
                hub.manager.sessions[name] = SimpleNamespace(status="ready", events=queue.Queue())
                hub.lines[name] = deque()
            hub.notice = "Model change requested; waiting for provider confirmation."
            hub.manager.sessions["two"].events.put({"type": "model_changed", "model": "other"})
            hub.poll()
            self.assertEqual(hub.notice, "Model change requested; waiting for provider confirmation.")
            hub.manager.sessions["one"].events.put({"type": "model_changed", "model": "m2"})
            hub.poll()
            self.assertEqual(hub.notice, "Provider confirmed model: m2.")
            hub.notice = "Loading model information for the selected session."
            hub.manager.sessions["one"].events.put({"type": "models_error", "message": "unavailable"})
            hub.poll()
            self.assertIn("Could not load", hub.notice)

    def test_cancel_approval_routes_only_to_selected_session(self):
        from collections import deque
        from threading import RLock
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            for name, provider in (("one", "kiro"), ("two", "codex")):
                hub.manager.sessions[name] = SimpleNamespace(status="ready", provider=provider, events=queue.Queue(), approvals={7: {}}, lock=RLock())
                hub.lines[name] = deque()
            with patch.object(hub.manager, "respond_permission") as respond:
                self.assertTrue(hub.submit("/cancel-approval 7"))
                respond.assert_called_once_with("one", 7, None, expected_request=hub.manager.sessions["one"].approvals[7])
                self.assertEqual(hub.notice, "Permission response sent to one.")
                hub.selected = 1
                self.assertEqual(hub.notice, "Permission response sent to one.")
                self.assertTrue(hub.submit("/cancel-approval 7"))
                respond.assert_called_with("two", 7, "cancel", expected_request=hub.manager.sessions["two"].approvals[7])
                self.assertEqual(hub.notice, "Permission response sent to two.")
                self.assertFalse(hub.submit("/cancel-approval 8"))
                self.assertEqual(respond.call_count, 2)

    def test_turn_end_discards_only_that_sessions_staged_answers(self):
        from collections import deque
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            for name in ("one", "two"):
                hub.manager.sessions[name] = SimpleNamespace(status="ready", events=queue.Queue())
                hub.lines[name] = deque()
                hub.current_response[name] = ""
            hub.answers = {("one", "1"): {"q": "old"}, ("two", "1"): {"q": "keep"}}
            hub.manager.sessions["one"].events.put({"type": "stopped", "status": "cancelled"})
            hub.poll()
            self.assertEqual(hub.answers, {("two", "1"): {"q": "keep"}})

    def test_resolved_request_discards_its_staged_answers(self):
        from collections import deque
        from threading import RLock
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            old, keep = {"id": 1}, {"id": 2}
            hub.manager.sessions["one"] = SimpleNamespace(status="running", events=queue.Queue(), session_id="thread-1",
                                                          lock=RLock(), approvals={2: keep})
            hub.lines["one"] = deque()
            hub.answers = {("one", "1"): {"q": "old"}, ("one", "2"): {"q": "keep"}}
            hub._answer_requests = {("one", "1"): old, ("one", "2"): keep}
            hub.manager.sessions["one"].events.put({"type": "provider_event", "message": {
                "method": "serverRequest/resolved", "params": {"threadId": "thread-1", "requestId": 1}}})
            hub.poll()
            self.assertEqual(hub.answers, {("one", "2"): {"q": "keep"}})

    def test_late_resolved_event_does_not_clear_replacement_request_answers(self):
        from collections import deque
        from threading import RLock
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            replacement = {"id": 1, "method": "item/tool/requestUserInput", "params": {"questions": [{"id": "q"}]}}
            hub.manager.sessions["one"] = SimpleNamespace(status="running", events=queue.Queue(), session_id="thread-1",
                                                          lock=RLock(), approvals={1: replacement})
            hub.lines["one"] = deque()
            hub.answers[("one", "1")] = {"q": "new answer"}
            hub._answer_requests[("one", "1")] = replacement
            hub.manager.sessions["one"].events.put({"type": "provider_event", "message": {
                "method": "serverRequest/resolved", "params": {"threadId": "thread-1", "requestId": 1}}})
            hub.poll()
            self.assertEqual(hub.answers[("one", "1")], {"q": "new answer"})
            self.assertIs(hub._answer_requests[("one", "1")], replacement)

    def test_long_streams_use_bounded_scrollback_entries(self):
        from collections import deque
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            hub.lines["worker"] = deque(maxlen=3)
            hub.current_response["worker"] = ""
            hub._append_response("worker", "x" * (MAX_DISPLAY_CHUNK_CHARS * 5))
            self.assertEqual(len(hub.lines["worker"]), 3)
            self.assertTrue(all(len(line) <= MAX_DISPLAY_CHUNK_CHARS for line in hub.lines["worker"]))
            self.assertEqual(len(hub.current_response["worker"]), MAX_DISPLAY_CHUNK_CHARS * 5)
            hub._append_replay("worker", "Agent", "y" * (MAX_DISPLAY_CHUNK_CHARS * 5))
            self.assertEqual(len(hub.lines["worker"]), 3)
            self.assertTrue(all(len(line) <= MAX_DISPLAY_CHUNK_CHARS for line in hub.lines["worker"]))
            self.assertTrue(all(line.startswith("[History] Agent: ") for line in hub.lines["worker"]))

    def test_inbox_tracks_each_turn_without_sending_context(self):
        from collections import deque
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            for name in ("one", "two"):
                hub.manager.sessions[name] = SimpleNamespace(status="ready", events=queue.Queue())
                hub.lines[name] = deque()
                hub.responses[name] = ""
                hub.current_response[name] = ""
                hub.scroll[name] = 0
            with patch.object(hub.manager, "send") as send:
                self.assertTrue(hub.submit("Review the tests"))
                hub.selected = 1
                self.assertTrue(hub.submit("Fix the build"))
                hub.manager.sessions["one"].events.put({"type": "completed", "status": "completed"})
                hub.manager.sessions["two"].events.put({"type": "error", "message": "failed"})
                self.assertTrue(hub.submit("/inbox"))
                self.assertEqual(send.call_count, 2)
                view = hub.lines["two"][-1]
                self.assertIn("one: submitted - Review the tests", view)
                self.assertIn("two: submitted - Fix the build", view)
                self.assertNotIn("two: sent - Fix the build", view)
                self.assertIn("one: turn completed - Review the tests", view)
                self.assertIn("two: error - Fix the build", view)
                self.assertNotIn("two: turn completed", view)
                self.assertEqual(hub.tasks, {})

    def test_activity_trail_updates_and_returns_to_selected_conversation(self):
        from collections import deque
        from threading import RLock
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), color=False)
            for name in ('one', 'two'):
                hub.manager.sessions[name] = SimpleNamespace(status='ready', events=queue.Queue(), approvals={}, lock=RLock())
                hub.lines[name] = deque([f'Conversation with {name}'])
                hub.scroll[name] = 0
            hub.selected = 1
            hub.tasks['one'] = 'Inspect the parser'
            hub.manager.sessions['one'].approvals[1] = {'method': 'session/request_permission'}
            with patch('companion_cli.hub.terminal.shutil.get_terminal_size',
                       return_value=SimpleNamespace(columns=80, lines=24)), patch.object(hub.manager, 'send') as send:
                self.assertTrue(hub.submit('/inbox'))
                view = hub.render()
                self.assertIn('ACTIVITY TRAIL', view)
                self.assertIn('Inspect the parser', view)
                self.assertIn('Submitted: Inspect the parser', view)
                self.assertIn('NEEDS REVIEW: 1 pending', view)
                self.assertIn('> o two [ready]', view)
                self.assertIn('TO two >', view)
                hub.manager.sessions['one'].status = 'running'
                self.assertIn('one [running]', hub.render())
                self.assertTrue(hub.submit('/back'))
                self.assertEqual(hub.active(), 'two')
                self.assertIn('Conversation with two', hub.render())
                send.assert_not_called()

    def test_inbox_does_not_track_rejected_messages_and_clears_on_workspace_change(self):
        from collections import deque
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as other:
            hub = Hub(Path(directory))
            hub.manager.sessions["one"] = SimpleNamespace(status="ready", events=queue.Queue())
            hub.lines["one"] = deque()
            with patch.object(hub.manager, "send", side_effect=RuntimeError("busy")):
                self.assertFalse(hub.submit("private task"))
            self.assertEqual(hub.tasks, {})
            self.assertEqual(list(hub.activity), [])
            hub._record_task("one", "private task")
            del hub.manager.sessions["one"]
            self.assertTrue(hub.submit(f'/workspace "{Path(other).as_posix()}"'))
            self.assertEqual(hub.tasks, {})
            self.assertEqual(list(hub.activity), [])

    def test_create_and_route_message_to_selected_session(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            with patch("companion_cli.hub.terminal.load_providers") as load, patch.object(hub.manager, "add") as add:
                from companion_cli.hub.providers import Provider
                load.return_value = {"codex": Provider("codex", sys.executable, "codex")}
                def record(name, factory, provider):
                    hub.manager.sessions[name] = type("Session", (), {"status": "ready", "events": queue.Queue()})()
                add.side_effect = record
                hub.submit('/agent new codex "reviewer"')
                self.assertEqual(hub.active(), "reviewer")
                with patch.object(hub.manager, "send") as send, patch.object(hub.manager, "list_models") as models:
                    hub.submit("Review the code")
                    send.assert_called_once_with("reviewer", "Review the code")
                    models.assert_called_once_with("reviewer")

    def test_request_review_shows_staged_answers_without_sending(self):
        from collections import deque
        from threading import RLock
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            request = {"method": "item/tool/requestUserInput", "params": {"questions": [{"id": "language", "question": "Which language?"}]}}
            hub.manager.sessions["reviewer"] = SimpleNamespace(status="running", events=queue.Queue(), approvals={7: request}, lock=RLock())
            hub.lines["reviewer"] = deque()
            hub.scroll["reviewer"] = 0
            with patch.object(hub.manager, "respond_input") as send:
                self.assertTrue(hub.submit("/answer 7 language Python"))
                self.assertTrue(hub.submit("/request 7"))
                self.assertIn('Staged answers (not yet sent): {"language": "Python"}', hub.lines["reviewer"][-1])
                send.assert_not_called()
                self.assertTrue(hub.submit("/send-answers 7"))
                send.assert_called_once_with("reviewer", 7, {"language": "Python"}, expected_request=request)

    def test_provider_escape_sequences_are_not_rendered(self):
        self.assertNotIn("\x1b", safe_text("\x1b]52;c;secret\x07"))

    def test_invalid_session_name_never_starts_a_provider(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            for name in (" reviewer ", "x" * 81, "bad\nname"):
                with self.subTest(name=name), patch.object(hub.manager, "add") as add:
                    with self.assertRaises(ValueError):
                        hub.add("codex", name)
                    add.assert_not_called()
                    self.assertEqual(hub.names(), [])
                    self.assertEqual(hub.lines, {})

    def test_busy_session_cannot_starve_other_session_events(self):
        from collections import deque
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            for name in ("chatty", "other"):
                hub.manager.sessions[name] = SimpleNamespace(status="ready", events=queue.Queue())
                hub.lines[name] = deque()
                hub.responses[name] = ""
                hub.current_response[name] = ""
                hub.scroll[name] = 0
            for _ in range(MAX_EVENTS_PER_SESSION_PER_POLL + 10):
                hub.manager.sessions["chatty"].events.put({"type": "provider_event", "message": {"method": "item/agentMessage/delta", "params": {"delta": "x"}}})
            hub.manager.sessions["other"].events.put({"type": "completed", "status": "completed"})
            hub.poll()
            self.assertIn("[completed] completed", hub.lines["other"])
            self.assertEqual(hub.manager.sessions["chatty"].events.qsize(), 10)
            self.assertIn("other", hub.unread)

    def test_new_output_does_not_move_scrolled_review(self):
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.manager import Session
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            session = Session('worker', SimpleNamespace(close=lambda: None), 'kiro', status='ready')
            hub.manager.sessions['worker'] = session
            hub.lines['worker'] = deque([f'REVIEW LINE {index:02}' for index in range(30)], maxlen=30)
            hub.responses['worker'] = ''
            hub.current_response['worker'] = ''
            hub.scroll['worker'] = 10
            try:
                with patch('companion_cli.hub.terminal.shutil.get_terminal_size',
                           return_value=SimpleNamespace(columns=80, lines=24)):
                    before = hub.render()
                    session.events.put({'type': 'provider_event', 'message': {
                        'method': 'item/agentMessage/delta', 'params': {'delta': 'new one\nnew two\nnew three'}}})
                    with patch.object(hub, '_entry_rows', wraps=hub._entry_rows) as count_rows:
                        hub.poll()
                        self.assertEqual(count_rows.call_count, 1)
                    after = hub.render()
                    self.assertIn('REVIEW LINE 05', before)
                    self.assertIn('REVIEW LINE 05', after)
                    other = Session('other', SimpleNamespace(close=lambda: None), 'kiro', status='ready')
                    hub.manager.sessions['other'] = other
                    hub.lines['other'] = deque()
                    hub.scroll['other'] = 0
                    hub.selected = 1
                    session.events.put({'type': 'provider_event', 'message': {
                        'method': 'item/agentMessage/delta', 'params': {'delta': '\nmore one\nmore two'}}})
                    hub.poll()
                    hub.selected = 0
                    self.assertIn('REVIEW LINE 05', hub.render())
                    hub.scroll_by(-10000)
                    self.assertIn('more two', hub.render())
                    session.events.put({'type': 'provider_event', 'message': {
                        'method': 'item/agentMessage/delta', 'params': {'delta': '\nFOLLOW LATEST'}}})
                    hub.poll()
                    self.assertIn('FOLLOW LATEST', hub.render())
                    self.assertEqual(hub.scroll['worker'], 0)
            finally:
                hub.close()

    def test_scrolled_view_clamps_to_oldest_retained_entry_after_eviction(self):
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.manager import Session
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            session = Session('worker', SimpleNamespace(close=lambda: None), 'kiro', status='ready')
            hub.manager.sessions['worker'] = session
            hub.lines['worker'] = deque(['REMOVE\n' * 8, 'KEEP FIRST\n' * 8, 'KEEP SECOND\n' * 8], maxlen=3)
            hub.scroll['worker'] = 1000
            try:
                with patch('companion_cli.hub.terminal.shutil.get_terminal_size',
                           return_value=SimpleNamespace(columns=80, lines=12)):
                    self.assertIn('REMOVE', hub.render())
                    session.events.put({'type': 'terminal_rejected'})
                    hub.poll()
                    self.assertIn('KEEP FIRST', hub.render())
                    self.assertNotIn('REMOVE', hub.render())
            finally:
                hub.close()

    def test_command_settings_result_does_not_move_scrolled_review(self):
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.manager import Session
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            session = Session('worker', SimpleNamespace(close=lambda: None), 'kiro', status='ready')
            hub.manager.sessions['worker'] = session
            hub.lines['worker'] = deque([f'REVIEW LINE {index:02}' for index in range(30)])
            hub.scroll['worker'] = 10
            token = object()
            hub._command_pending['worker'] = token
            hub._command_events.put(('worker', session, token, 'get', {'mode': 'ask'}, None))
            try:
                with patch('companion_cli.hub.terminal.shutil.get_terminal_size',
                           return_value=SimpleNamespace(columns=80, lines=24)):
                    self.assertIn('REVIEW LINE 05', hub.render())
                    hub.poll()
                    self.assertIn('REVIEW LINE 05', hub.render())
                    hub.scroll_by(-10000)
                    self.assertIn('[Cof-Ai command permission] ask', hub.render())
            finally:
                hub.close()

    def test_pending_activity_blocks_a_new_prompt_without_sending(self):
        from collections import deque
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            hub.manager.sessions["chatty"] = SimpleNamespace(status="ready", events=queue.Queue())
            hub.lines["chatty"] = deque()
            hub.responses["chatty"] = ""
            hub.current_response["chatty"] = ""
            hub.scroll["chatty"] = 0
            for _ in range(MAX_EVENTS_PER_SESSION_PER_POLL + 1):
                hub.manager.sessions["chatty"].events.put({"type": "provider_event", "message": {"method": "unknown"}})
            with patch.object(hub.manager, "send") as send:
                self.assertFalse(hub.submit("my message"))
                send.assert_not_called()
                self.assertIn("earlier session activity", hub.notice)

    def test_streamed_response_normalizes_split_crlf_and_sanitizes_lone_cr(self):
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.manager import Session
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            for name in ('one', 'two'):
                session = Session(name, SimpleNamespace(close=lambda: None), 'kiro', status='ready')
                hub.manager.sessions[name] = session
                hub.lines[name] = deque()
                hub.responses[name] = ''
                hub.current_response[name] = ''
                hub.scroll[name] = 0
            try:
                hub._append_response('one', 'first\r')
                hub._append_response('two', 'other\r\nline')
                hub._append_response('one', '\nsecond\rX\r')
                self.assertEqual(hub.current_response['one'], 'first\nsecond?X')
                self.assertEqual(hub.current_response['two'], 'other\nline')
                hub.manager.sessions['one'].events.put({'type': 'completed', 'status': 'done'})
                hub.poll()
                self.assertEqual(hub.responses['one'], 'first\nsecond?X?')
                self.assertIn('Agent: first\nsecond?X?', ''.join(hub.lines['one']))
                self.assertNotIn('one', hub._response_pending_cr)
            finally:
                hub.close()

    def test_pending_response_carriage_return_is_flushed_on_interrupted_turn(self):
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.manager import Session
        for outcome in ('stopped', 'error', 'disconnected'):
            with self.subTest(outcome=outcome), tempfile.TemporaryDirectory() as directory:
                hub = Hub(Path(directory))
                session = Session('worker', SimpleNamespace(close=lambda: None), 'kiro', status='ready')
                hub.manager.sessions['worker'] = session
                hub.lines['worker'] = deque()
                hub.responses['worker'] = ''
                hub.current_response['worker'] = ''
                hub.scroll['worker'] = 0
                try:
                    hub._append_response('worker', 'partial\r')
                    session.events.put({'type': outcome})
                    hub.poll()
                    self.assertIn('Agent: partial?', ''.join(hub.lines['worker']))
                    self.assertNotIn('worker', hub._response_pending_cr)
                    self.assertEqual(hub.responses['worker'], '')
                finally:
                    hub.close()

    def test_pending_activity_preserves_staged_role_and_share(self):
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.manager import Session
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            session = Session('target', SimpleNamespace(close=lambda: None), 'kiro', status='ready')
            hub.manager.sessions['target'] = session
            hub.lines['target'] = deque()
            hub.responses['target'] = ''
            hub.current_response['target'] = ''
            hub.scroll['target'] = 0
            draft = ('target', session, 'reviewer', 'Role: Reviewer', 'ask')
            hub._role_draft = draft
            def fill():
                for _ in range(MAX_EVENTS_PER_SESSION_PER_POLL + 1):
                    session.events.put({'type': 'provider_event', 'message': {'method': 'unknown'}})
            try:
                fill()
                self.assertFalse(hub.submit('/role apply'))
                self.assertIn('earlier session activity', hub.notice)
                self.assertIs(hub._role_draft, draft)
                self.assertFalse(session.busy)
                hub.poll()
                share = ('source', 'target', 'explicitly reviewed context')
                hub.share_draft = share
                fill()
                self.assertFalse(hub.submit('/send-share'))
                self.assertIn('earlier session activity', hub.notice)
                self.assertIs(hub.share_draft, share)
                self.assertFalse(session.busy)
            finally:
                hub.close()

    def test_tool_activity_does_not_become_a_shareable_response(self):
        from collections import deque
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            hub.manager.sessions["worker"] = SimpleNamespace(status="running", events=queue.Queue())
            hub.lines["worker"] = deque()
            hub.responses["worker"] = ""
            hub.current_response["worker"] = ""
            hub.scroll["worker"] = 0
            hub.manager.sessions["worker"].events.put({"type": "provider_event", "message": {
                "method": "session/update", "params": {"update": {
                    "sessionUpdate": "tool_call", "title": "Read project", "status": "in_progress"}}}})
            hub.poll()
            self.assertIn("[Tool: Read project | in_progress]", hub.lines["worker"])
            self.assertEqual(hub.current_response["worker"], "")

    def test_new_turn_invalidates_previous_shareable_response_even_if_it_fails(self):
        from collections import deque
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            for name in ("source", "target"):
                hub.manager.sessions[name] = SimpleNamespace(status="ready", events=queue.Queue())
                hub.lines[name] = deque()
                hub.responses[name] = "old answer" if name == "source" else ""
                hub.current_response[name] = ""
                hub.scroll[name] = 0
            hub.response_truncated.add("source")
            with patch.object(hub.manager, "send"):
                self.assertTrue(hub.submit("new task"))
                self.assertEqual(hub.responses["source"], "")
                self.assertNotIn("source", hub.response_truncated)
                hub.current_response["source"] = "partial answer"
                hub.manager.sessions["source"].events.put({"type": "error", "message": "turn failed"})
                hub.poll()
                hub.selected = 1
                self.assertFalse(hub.submit("/share source"))
                self.assertIsNone(hub.share_draft)

    def test_replayed_messages_do_not_enter_shareable_response(self):
        from collections import deque
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            hub.manager.sessions["worker"] = SimpleNamespace(status="starting", events=queue.Queue())
            hub.lines["worker"] = deque()
            hub.responses["worker"] = ""
            hub.current_response["worker"] = ""
            hub.scroll["worker"] = 0
            for role, value in (("user_message_chunk", "Old prompt"), ("agent_message_chunk", "Old response")):
                hub.manager.sessions["worker"].events.put({"type": "provider_event", "replay": True, "message": {
                    "method": "session/update", "params": {"update": {"sessionUpdate": role, "content": {"text": value}}}}})
            hub.poll()
            self.assertIn("[History] You: Old prompt", hub.lines["worker"])
            self.assertIn("[History] Agent: Old response", hub.lines["worker"])
            self.assertEqual(hub.current_response["worker"], "")

    def test_replayed_history_labels_and_normalizes_newlines_without_sharing(self):
        from collections import deque
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            session = SimpleNamespace(status='starting', events=queue.Queue())
            hub.manager.sessions['worker'] = session
            hub.lines['worker'] = deque()
            hub.responses['worker'] = ''
            hub.current_response['worker'] = ''
            hub.scroll['worker'] = 0
            for role, text in (('user_message_chunk', 'old\r'), ('user_message_chunk', '\nquestion'),
                               ('agent_message_chunk', 'answer\r')):
                session.events.put({'type': 'provider_event', 'replay': True, 'message': {
                    'method': 'session/update', 'params': {'update': {'sessionUpdate': role, 'content': {'text': text}}}}})
            session.events.put({'type': 'ready'})
            session.events.put({'type': 'provider_event', 'message': {'method': 'cofai/resumed_history', 'params': {
                'messages': [{'role': 'user', 'text': 'previous\r\nquestion'},
                             {'role': 'agent', 'text': 'previous\r\nanswer'}]}}})
            hub.poll()
            output = '\n'.join(hub.lines['worker'])
            self.assertIn('[History] You: old\nquestion', output)
            self.assertIn('[History] Agent: answer?', output)
            self.assertIn('[History] You: previous\nquestion', output)
            self.assertIn('[History] Agent: previous\nanswer', output)
            self.assertNotIn('worker', hub._replay_pending_cr)
            self.assertEqual(hub.current_response['worker'], '')
            self.assertEqual(hub.responses['worker'], '')
            hub.lines['worker'].clear()
            hub._append_replay('worker', 'You', 'old question\r')
            hub._append_replay('worker', 'Agent', '\nanswer')
            self.assertIn('[History] You: old question?', hub.lines['worker'])
            self.assertIn('[History] Agent: \nanswer', hub.lines['worker'])

    def test_close_removes_only_selected_session_display(self):
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.manager import Session
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            for name in ("one", "two"):
                hub.manager.sessions[name] = Session(name, SimpleNamespace(close=lambda: None), 'codex', status='ready')
                hub.lines[name] = deque([name])
                hub.responses[name] = ""
                hub.current_response[name] = ""
                hub.scroll[name] = 0
                hub.session_providers[name] = "codex"
            def close_session(name):
                del hub.manager.sessions[name]
            with patch.object(hub.manager, "close_session", side_effect=close_session) as close:
                hub.submit("/agent close")
                close.assert_called_once_with("one")
                self.assertEqual(hub.names(), ["two"])
                self.assertEqual(list(hub.lines["two"]), ["two"])
                self.assertNotIn("one", hub.lines)

    def test_new_agent_can_select_model_explicitly(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            with patch.object(hub, "add") as add:
                hub.submit('/agent new codex reviewer --model example-model')
                add.assert_called_once_with("codex", "reviewer", model="example-model")
            with patch.object(hub, "add") as add:
                hub.submit('/agent new codex --model')
                add.assert_not_called()
                self.assertIn("--model MODEL", hub.notice)

    def test_new_agent_without_provider_shows_choices_without_starting_one(self):
        from companion_cli.hub.providers import Provider
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            try:
                providers = {'available': Provider('available', sys.executable, 'acp'),
                             'missing': Provider('missing', str(Path(directory) / 'missing.exe'), 'acp')}
                with patch.object(hub, 'add') as add, \
                     patch('companion_cli.hub.terminal.load_providers', return_value=providers), \
                     patch('companion_cli.hub.terminal.shutil.get_terminal_size',
                           return_value=os.terminal_size((40, 20))):
                    for command in ('/agent new',):
                        hub.inbox_view = True
                        self.assertTrue(hub.submit(command), hub.notice)
                        self.assertFalse(hub.inbox_view)
                        output = '\n'.join(hub.system_lines)
                        self.assertIn('/agent new PROVIDER', output)
                        self.assertIn('available (acp): file found', output)
                        self.assertIn('missing (acp): missing file', output)
                        self.assertIn('does not verify login', output)
                        self.assertIn('Choose a provider', hub.render())
                    add.assert_not_called()
                with patch.object(hub, 'add') as add, \
                     patch('companion_cli.hub.terminal.load_providers', return_value={}):
                    self.assertTrue(hub.submit('/agent new'))
                    self.assertIn('None found. Use /providers or /provider add.', '\n'.join(hub.system_lines))
                    add.assert_not_called()
            finally:
                hub.close()

    def test_workspace_command_shows_full_path_without_changing_it(self):
        with tempfile.TemporaryDirectory(prefix="cofai workspace path ") as directory:
            root = Path(directory)
            hub = Hub(root)
            try:
                self.assertTrue(hub.submit('/workspace'), hub.notice)
                self.assertEqual(hub.workspace, root.resolve())
                self.assertIn(str(root.resolve()), '\n'.join(hub.system_lines))
                self.assertFalse(hub.manager.sessions)
            finally:
                hub.close()

    def test_workspace_header_keeps_project_name_and_marks_shortening(self):
        from types import SimpleNamespace
        from companion_cli.hub.display_cells import cells
        with tempfile.TemporaryDirectory(prefix='cofai long workspace ') as directory:
            project = Path(directory) / ('long-parent-' * 6) / 'project-name'
            project.mkdir(parents=True)
            for width, plain, pixels in ((80, False, False), (40, False, False),
                                         (40, True, False), (80, False, True)):
                with self.subTest(width=width, plain=plain, pixels=pixels):
                    hub = Hub(project, plain=plain)
                    try:
                        if pixels:
                            hub._pixel_frames = (('companion',) * 5, ('crystal',) * 4)
                        with patch('companion_cli.hub.terminal.shutil.get_terminal_size',
                                   return_value=SimpleNamespace(columns=width, lines=24)):
                            header, _, _ = hub._layout(width, 24)
                            row = next(line for line in header if 'project-name' in line)
                            self.assertIn('...', row)
                            self.assertLess(cells(row), width)
                    finally:
                        hub.close()

    def test_new_agent_missing_option_value_never_starts_or_stages(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            try:
                with patch.object(hub, "add") as add, patch.object(hub, "_role_action") as role:
                    for invalid in ("/agent new kiro --role --terminal scout",
                                    "/New Agent kiro --role --terminal-input scout",
                                    "/agent new kiro --role --trust-workspace scout",
                                    "/agent new kiro --model --terminal example",
                                    "/agent new kiro --model --terminal-input example",
                                    "/agent new kiro --model --trust-workspace example",
                                    '/agent new kiro --role ""', '/agent new kiro --model ""'):
                        self.assertFalse(hub.submit(invalid), invalid)
                    add.assert_not_called()
                    role.assert_not_called()
            finally:
                hub.close()

    def test_long_composer_displays_latest_typed_text(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            hub.draft = "a" * 300 + "ENDMARKER"
            self.assertIn("ENDMARKER", hub.render())

    def test_crystal_trail_layout_preserves_session_and_review_on_resize(self):
        import re
        from collections import deque
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), color=True)
            for name, status in (("Kiro", "running"), ("Codex", "ready")):
                hub.manager.sessions[name] = SimpleNamespace(status=status, events=queue.Queue())
                hub.lines[name] = deque()
                hub.scroll[name] = 0
            hub.unread.add("Codex")
            hub.lines['Kiro'].extend(['You: Check the parser.', 'Agent: Investigating.',
                                      'Approval 1 (@1): review before deciding'])
            for width, height in ((80, 24), (40, 20), (40, 12)):
                with self.subTest(width=width, height=height), patch(
                        'companion_cli.hub.terminal.shutil.get_terminal_size',
                        return_value=SimpleNamespace(columns=width, lines=height)):
                    rendered = hub.render()
                    plain = re.sub(r'\x1b\[[0-9;]*[A-Za-z]', '', rendered)
                    self.assertIn('>Kiro [running]', plain)
                    self.assertIn('Approval 1 (@1)', plain)
                    self.assertIn('TO Kiro >', plain)
                    self.assertLessEqual(len(plain.splitlines()), height)
                    self.assertTrue(all(len(line) < width for line in plain.splitlines()))
            with patch('companion_cli.hub.terminal.shutil.get_terminal_size',
                       return_value=SimpleNamespace(columns=80, lines=24)):
                self.assertIn('/\\_/\\', hub.render())
                self.assertIn('Codex [ready] *', hub.render())

    def test_plain_and_no_color_modes_remove_decorative_color(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory, patch(
                'companion_cli.hub.terminal.shutil.get_terminal_size',
                return_value=SimpleNamespace(columns=80, lines=24)):
            plain = Hub(Path(directory), plain=True, color=True).render()
            self.assertIn('Cof-Ai |', plain)
            self.assertNotIn('CRYSTAL TRAIL', plain)
            self.assertNotIn('\x1b[32m', plain)
            with patch.dict('os.environ', {'NO_COLOR': ''}), patch('sys.stdout.isatty', return_value=True):
                uncolored = Hub(Path(directory)).render()
            self.assertIn('CRYSTAL TRAIL', uncolored)
            self.assertNotIn('\x1b[32m', uncolored)
            self.assertNotIn('\x1b[36m', uncolored)

    def test_selected_session_remains_visible_when_many_are_open(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            for index in range(12):
                hub.manager.sessions[f"worker-{index}"] = SimpleNamespace(status="ready", events=queue.Queue())
            hub.selected = 11
            hub.unread.add("worker-0")
            with patch("companion_cli.hub.terminal.shutil.get_terminal_size", return_value=SimpleNamespace(columns=50, lines=20)):
                self.assertIn("[12/12] >worker-11 [ready]", hub.render())
                self.assertIn("1 other unread", hub.render())

    def test_long_similar_names_remain_distinguishable_in_composer(self):
        from collections import deque
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), color=False)
            names = ('shared-very-long-agent-name-alpha', 'shared-very-long-agent-name-bravo')
            for name in names:
                hub.manager.sessions[name] = SimpleNamespace(status='ready', events=queue.Queue())
                hub.lines[name] = deque()
            with patch('companion_cli.hub.terminal.shutil.get_terminal_size',
                       return_value=SimpleNamespace(columns=40, lines=20)):
                for plain in (False, True):
                    with self.subTest(plain=plain):
                        hub.plain = plain
                        hub.select_session(0)
                        first = hub.render().splitlines()[-1]
                        hub.select_session(1)
                        second = hub.render().splitlines()[-1]
                        self.assertIn('[1/2] TO ', first)
                        self.assertIn('[2/2] TO ', second)
                        self.assertIn('~', first)
                        self.assertIn('alpha', first)
                        self.assertIn('bravo', second)
                        self.assertNotEqual(first, second)

    def test_wide_text_wraps_within_terminal_cells_and_keeps_combining_marks(self):
        import re
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.display_cells import cells
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), color=False)
            name = 'reviewer-' + '猫' * 12 + '-alpha'
            hub.manager.sessions[name] = SimpleNamespace(status='ready', events=queue.Queue())
            text = 'Agent: ' + '猫' * 45 + ' cafe\u0301'
            hub.lines[name] = deque([text])
            hub.draft = '🐈' * 30 + 'END'
            with patch('companion_cli.hub.terminal.shutil.get_terminal_size',
                       return_value=SimpleNamespace(columns=40, lines=20)):
                wrapped = hub._wrapped_body(36)
                self.assertEqual(''.join(wrapped), text)
                self.assertTrue(all(cells(line) <= 35 for line in wrapped))
                rendered = re.sub(r'\x1b\[[0-9;]*[A-Za-z]', '', hub.render())
                self.assertTrue(all(cells(line) < 40 for line in rendered.splitlines()))
                self.assertIn('END', rendered.splitlines()[-1])
                self.assertIn('[1/1] TO ', rendered.splitlines()[-1])
                boundary = 'x' * 34 + 'e\u0301' + 'z'
                hub.lines[name] = deque([boundary])
                wrapped = hub._wrapped_body(36)
                self.assertEqual(''.join(wrapped), boundary)
                self.assertTrue(wrapped[0].endswith('e\u0301'))

    def test_session_switch_preserves_each_draft_without_crossing_recipients(self):
        from collections import deque
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            for name in ('one', 'two'):
                hub.manager.sessions[name] = SimpleNamespace(status='ready', events=queue.Queue())
                hub.lines[name] = deque()
            hub.draft = 'private draft for one'
            hub.select_session(1)
            self.assertEqual(hub.active(), 'two')
            self.assertEqual(hub.draft, '')
            hub.draft = 'draft for two'
            hub.select_session(0)
            self.assertEqual(hub.draft, 'private draft for one')
            self.assertTrue(hub.submit('/agent select two'))
            self.assertEqual(hub.active(), 'two')
            self.assertEqual(hub.draft, 'draft for two')
            hub.select_session(0)
            self.assertEqual(hub.draft, 'private draft for one')

    def test_closing_session_discards_its_draft_instead_of_moving_it(self):
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.manager import Session
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            for name in ('one', 'two'):
                hub.manager.sessions[name] = Session(name, SimpleNamespace(close=lambda: None), 'codex', status='ready')
                hub.lines[name] = deque()
            hub.draft = 'private draft for one'
            hub.select_session(1)
            hub.draft = 'private draft for two'
            with patch.object(hub.manager, 'close_session', side_effect=lambda name: hub.manager.sessions.pop(name)):
                self.assertTrue(hub.submit('/agent close'))
            self.assertEqual(hub.active(), 'one')
            self.assertEqual(hub.draft, 'private draft for one')
            self.assertNotIn('two', hub._drafts)

    def test_agent_command_lists_and_selects_without_starting_a_provider(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            for name in ("one", "reviewer"):
                hub.manager.sessions[name] = SimpleNamespace(status="ready", events=queue.Queue())
                from collections import deque
                hub.lines[name] = deque()
            hub.unread.add("reviewer")
            with patch.object(hub.manager, "add") as add:
                self.assertTrue(hub.submit("/agent"))
                self.assertIn("reviewer (ready)", hub.lines["one"][-1])
                self.assertTrue(hub.submit("/agent select REVIEWER"))
                self.assertEqual(hub.active(), "reviewer")
                self.assertNotIn("reviewer", hub.unread)
                add.assert_not_called()

    def test_workspace_switch_requires_no_live_sessions(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            other = root / "other project"
            other.mkdir()
            hub = Hub(root)
            hub.submit(f'/workspace "{other.as_posix()}"')
            self.assertEqual(hub.workspace, other.resolve())
            hub.manager.sessions["active"] = SimpleNamespace(status="ready", events=queue.Queue())
            hub.submit(f'/workspace "{root.as_posix()}"')
            self.assertEqual(hub.workspace, other.resolve())
            self.assertIn("Close all live sessions", hub.notice)

    def test_streamed_chunks_join_and_sharing_requires_review_and_confirmation(self):
        from collections import deque
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            for name in ("source", "target"):
                hub.manager.sessions[name] = SimpleNamespace(status="ready", events=queue.Queue())
                hub.lines[name] = deque(maxlen=2000)
                hub.responses[name] = ""
                hub.current_response[name] = ""
                hub.scroll[name] = 0
            events = hub.manager.sessions["source"].events
            for text in ("Hello ", "there"):
                events.put({"type": "provider_event", "message": {"method": "item/agentMessage/delta", "params": {"delta": text}}})
            events.put({"type": "completed"})
            hub.poll()
            self.assertEqual(hub.responses["source"], "Hello there")
            self.assertIn("Agent: Hello there", hub.lines["source"])
            hub.responses["target"] = "older target response"
            hub.selected = 1
            with patch.object(hub.manager, "send") as send:
                hub.submit("/share source")
                send.assert_not_called()
                self.assertIn("Hello there", hub.render())
                hub.submit("/send-share")
                self.assertEqual(send.call_args.args[0], "target")
                self.assertIn("Hello there", send.call_args.args[1])
                self.assertEqual(hub.responses["target"], "")

    def test_live_share_is_explicit_labeled_and_frozen_for_target(self):
        from collections import deque
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            for name in ("source", "target", "other"):
                hub.manager.sessions[name] = SimpleNamespace(status="running" if name == "source" else "ready",
                                                             busy=name == "source", events=queue.Queue())
                hub.lines[name] = deque()
                hub.responses[name] = ""
                hub.current_response[name] = ""
                hub.scroll[name] = 0
            hub._append_response("source", "First live update")
            hub.selected = 1
            with patch.object(hub.manager, "send") as send:
                self.assertTrue(hub.submit("/share-live source"), hub.notice)
                send.assert_not_called()
                self.assertIn("Partial response snapshot", str(hub.lines["target"]))
                hub._append_response("source", " and a later update")
                hub.selected = 2
                self.assertFalse(hub.submit("/send-share"))
                send.assert_not_called()
                hub.selected = 1
                self.assertTrue(hub.submit("/send-share"), hub.notice)
                sent_name, sent_text = send.call_args.args
                self.assertEqual(sent_name, "target")
                self.assertIn("Partial response snapshot", sent_text)
                self.assertIn("First live update", sent_text)
                self.assertNotIn("later update", sent_text)
                self.assertNotIn("First live update", str(hub.lines["other"]))

    def test_staged_share_cannot_be_replaced_and_can_be_reviewed_again(self):
        from collections import deque
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            for name in ("source", "target", "other"):
                hub.manager.sessions[name] = SimpleNamespace(status="ready", busy=False, events=queue.Queue())
                hub.lines[name] = deque(maxlen=2000)
                hub.responses[name] = ""
                hub.current_response[name] = ""
                hub.scroll[name] = 0
            hub.responses["source"] = "First response"
            hub.responses["other"] = "Different response"
            hub.selected = 1
            with patch.object(hub.manager, "send") as send:
                self.assertFalse(hub.submit("/share TARGET"))
                self.assertTrue(hub.submit("/share SOURCE"))
                original = hub.share_draft
                self.assertFalse(hub.submit("/share other"))
                self.assertFalse(hub.submit("/share-live other"))
                self.assertIs(hub.share_draft, original)
                hub.lines["target"].clear()
                self.assertTrue(hub.submit("/share-review"))
                self.assertIn("First response", str(hub.lines["target"]))
                hub.selected = 2
                self.assertFalse(hub.submit("/share-review"))
                self.assertFalse(hub.submit("/send-share"))
                self.assertFalse(hub.submit("/discard-share"))
                self.assertIs(hub.share_draft, original)
                send.assert_not_called()
                hub.selected = 1
                self.assertTrue(hub.submit("/send-share"))
                sent = send.call_args.args
                self.assertEqual(sent[0], "target")
                self.assertIn("First response", sent[1])
                self.assertNotIn("Different response", sent[1])
                self.assertIsNone(hub.share_draft)
                self.assertFalse(hub.submit("/discard-share"))
                self.assertTrue(hub.submit("/share source"))
                self.assertTrue(hub.submit("/discard-share"))
                self.assertIsNone(hub.share_draft)

    def test_live_share_requires_running_source_and_marks_truncation(self):
        from collections import deque
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            for name in ("source", "target"):
                hub.manager.sessions[name] = SimpleNamespace(status="ready", busy=False, events=queue.Queue())
                hub.lines[name] = deque()
                hub.responses[name] = ""
                hub.current_response[name] = ""
                hub.scroll[name] = 0
            hub.selected = 1
            self.assertFalse(hub.submit("/share-live source"))
            hub.manager.sessions["source"].status = "running"
            hub.manager.sessions["source"].busy = True
            self.assertFalse(hub.submit("/share-live source"))
            hub._append_response("source", "x" * 100_001)
            with patch.object(hub.manager, "send") as send:
                self.assertTrue(hub.submit("/share-live SOURCE"), hub.notice)
                self.assertIn("Earlier response text omitted", hub.share_draft[2])
                self.assertTrue(hub.submit("/send-share"), hub.notice)
                self.assertIn("Earlier response text omitted", send.call_args.args[1])

    def test_completed_final_text_does_not_duplicate_streamed_answer(self):
        from collections import deque
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            hub.manager.sessions["one"] = SimpleNamespace(status="ready", events=queue.Queue())
            hub.lines["one"] = deque()
            hub.responses["one"] = ""
            hub.current_response["one"] = ""
            hub._append_response("one", "Hello")
            hub.manager.sessions["one"].events.put({"type": "completed", "final_text": "Hello"})
            hub.poll()
            self.assertEqual(hub.responses["one"], "Hello")
            self.assertEqual(sum(line.count("Hello") for line in hub.lines["one"]), 1)

    def test_completed_final_text_is_shareable_when_no_stream_was_delivered(self):
        from collections import deque
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            hub.manager.sessions["one"] = SimpleNamespace(status="ready", events=queue.Queue())
            hub.lines["one"] = deque()
            hub.responses["one"] = ""
            hub.current_response["one"] = ""
            hub.manager.sessions["one"].events.put({"type": "completed", "final_text": "The answer", "final_text_truncated": True})
            hub.poll()
            self.assertEqual(hub.responses["one"], "The answer")
            self.assertIn("one", hub.response_truncated)
            self.assertTrue(any("Earlier response text omitted" in line for line in hub.lines["one"]))

    def test_truncated_shared_response_is_explicit_in_preview_and_sent_text(self):
        from collections import deque
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            for name in ("source", "target"):
                hub.manager.sessions[name] = SimpleNamespace(status="ready", events=queue.Queue())
                hub.lines[name] = deque(maxlen=2000)
                hub.responses[name] = ""
                hub.current_response[name] = ""
                hub.scroll[name] = 0
            hub._append_response("source", "x" * 100_001)
            hub.manager.sessions["source"].events.put({"type": "completed"})
            hub.poll()
            hub.selected = 1
            with patch.object(hub.manager, "send") as send:
                hub.submit("/share source")
                self.assertTrue(any("Earlier response text omitted" in line for line in hub.lines["target"]))
                send.assert_not_called()
                hub.submit("/send-share")
                self.assertIn("Earlier response text omitted", send.call_args.args[1])

    def test_save_and_resume_are_explicit_and_workspace_scoped(self):
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.session_store import SessionStore
        from companion_cli.hub.manager import Session
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hub = Hub(root)
            hub.store = SessionStore(root, data_dir=root / "metadata")
            session = Session('reviewer', SimpleNamespace(close=lambda: None), 'codex', status='ready')
            session.session_id = 'thread-123'
            hub.manager.sessions['reviewer'] = session
            hub.session_providers["reviewer"] = "codex"
            hub.lines["reviewer"] = deque()
            restored = Hub(root)
            restored.store = hub.store
            try:
                hub.submit("/save-session")
                self.assertEqual(hub.store.list()[0].session_id, "thread-123")
                self.assertEqual(restored.names(), [])
                with patch.object(restored, "add") as add:
                    restored.submit("/resume reviewer")
                    add.assert_called_once_with("codex", "reviewer", resume_id="thread-123")
                with patch.object(hub.manager, "close_session") as close:
                    self.assertTrue(hub.submit("/forget-session REVIEWER"))
                    self.assertEqual(hub.store.list(), [])
                    self.assertIn("reviewer", hub.manager.sessions)
                    close.assert_not_called()
                    self.assertFalse(hub.submit("/forget-session reviewer"))
            finally:
                restored.close()
                hub.close()

    def test_save_session_requires_explicit_replacement_for_a_different_session(self):
        from collections import deque
        from types import SimpleNamespace
        from companion_cli.hub.session_store import SessionStore
        from companion_cli.hub.manager import Session
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hub = Hub(root)
            hub.store = SessionStore(root, data_dir=root / 'metadata')
            hub.store.save('reviewer', 'kiro', 'old-id')
            session = Session('reviewer', SimpleNamespace(close=lambda: None), 'codex', status='ready')
            session.session_id = 'new-id'
            hub.manager.sessions['reviewer'] = session
            hub.session_providers['reviewer'] = 'codex'
            hub.lines['reviewer'] = deque()
            try:
                self.assertFalse(hub.submit('/save-session'))
                self.assertIn('--replace', hub.notice)
                self.assertEqual(hub.store.list()[0].session_id, 'old-id')
                self.assertTrue(hub.submit('/save-session --replace'), hub.notice)
                self.assertEqual((hub.store.list()[0].provider, hub.store.list()[0].session_id), ('codex', 'new-id'))
            finally:
                hub.close()
