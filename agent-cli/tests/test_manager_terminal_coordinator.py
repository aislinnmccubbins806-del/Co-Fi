"""SessionManager routing and cleanup for an optional ACP coordinator."""
import queue
import threading
import time
import unittest

from companion_cli.hub.manager import SessionManager


class Adapter:
    def __init__(self):
        self.session_id = "provider-session"
        self.incoming = queue.Queue()
        self.closed = threading.Event()
        self.prompt_release = threading.Event()
        self.expired = []

    def start(self):
        return self.session_id

    def next_event(self, timeout=None):
        return self.incoming.get(timeout=timeout)

    def prompt(self, text):
        if not self.prompt_release.wait(3):
            raise RuntimeError("test timeout")
        return {"stopReason": "end_turn"}

    def clear_turn_requests(self):
        expired, self.expired = self.expired, []
        return expired

    def clear_pending_requests(self):
        pass

    def close(self):
        self.closed.set()
        self.prompt_release.set()


class Coordinator:
    def __init__(self):
        self.submitted, self.cancelled = [], []
        self.submitted_event, self.cancelled_event, self.closed = threading.Event(), threading.Event(), threading.Event()
        self.fail_submit = False

    def submit(self, message):
        if self.fail_submit:
            raise RuntimeError("capacity exhausted")
        self.submitted.append(message)
        self.submitted_event.set()

    def cancel(self, message):
        self.cancelled.append(message)
        self.cancelled_event.set()

    def close(self):
        self.closed.set()


class ManagerTerminalCoordinatorTests(unittest.TestCase):
    def setUp(self):
        self.adapter, self.coordinator = Adapter(), Coordinator()
        self.cleaned = threading.Event()
        self.manager = SessionManager(on_terminal_failure=lambda _: self.cleaned.set())
        self.session = self.manager.add("agent", lambda: self.adapter, provider="kiro",
                                        terminal_factory=lambda session: self.coordinator)
        self.addCleanup(self.manager.close)
        deadline = time.monotonic() + 3
        while self.session.status == "starting" and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertEqual(self.session.status, "ready")

    def test_routes_exact_request_and_cancel_then_cleans_up_on_disconnect(self):
        request = {"id": 4, "method": "terminal/create", "params": {"sessionId": "provider-session", "command": "test"}}
        self.adapter.incoming.put(request)
        self.assertTrue(self.coordinator.submitted_event.wait(3))
        self.assertIs(self.coordinator.submitted[0], request)
        self.adapter.incoming.put({"method": "$/cancel_request", "params": {"requestId": 4},
                                   "_cancelled_terminal_request": request})
        self.assertTrue(self.coordinator.cancelled_event.wait(3))
        self.assertIs(self.coordinator.cancelled[0], request)
        self.adapter.incoming.put({"method": "cofai/transport_closed", "params": {"reason": "closed"}})
        self.assertTrue(self.coordinator.closed.wait(3))
        self.assertTrue(self.cleaned.wait(3))
        self.assertEqual(self.session.status, "disconnected")

    def test_old_permission_cancellation_does_not_remove_replacement(self):
        old = {'id': 4, 'method': 'session/request_permission', 'params': {'sessionId': 'provider-session'}}
        replacement = {'id': 4, 'method': 'session/request_permission', 'params': {'sessionId': 'provider-session'}}
        with self.session.lock:
            self.session.approvals[4] = replacement
        self.adapter.incoming.put({'method': '$/cancel_request', 'params': {'requestId': 4},
                                   '_cancelled_permission_request': old})
        self.adapter.incoming.put({'method': 'fixture/after_cancel', 'params': {}})
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            with self.session.events.mutex:
                if any(event.get('message', {}).get('method') == 'fixture/after_cancel'
                       for event in self.session.events.queue):
                    break
            time.sleep(.01)
        else:
            self.fail('Cancellation was not processed')
        with self.session.lock:
            self.assertIs(self.session.approvals[4], replacement)
        self.assertEqual(self.session.status, 'ready')

    def test_invalid_session_and_submit_failure_fail_closed(self):
        self.adapter.incoming.put({"id": 4, "method": "terminal/create", "params": {"sessionId": "other"}})
        self.assertTrue(self.coordinator.closed.wait(3))
        self.assertTrue(self.cleaned.wait(3))
        self.assertEqual(self.session.status, "error")
        self.assertFalse(self.coordinator.submitted)

    def test_submit_failure_stops_session_without_waiting_for_ui(self):
        self.coordinator.fail_submit = True
        self.adapter.incoming.put({"id": 4, "method": "terminal/create", "params": {"sessionId": "provider-session"}})
        self.assertTrue(self.coordinator.closed.wait(3))
        self.assertTrue(self.cleaned.wait(3))
        self.assertTrue(self.adapter.closed.wait(3))
        self.assertEqual(self.session.status, "error")

    def test_turn_completion_cancels_expired_create_without_closing_controller(self):
        while not self.session.events.empty():
            self.session.events.get_nowait()
        request = {"id": 4, "method": "terminal/create", "params": {"sessionId": "provider-session"}}
        self.adapter.expired = [request]
        self.manager.send("agent", "hello")
        self.adapter.prompt_release.set()
        self.assertTrue(self.coordinator.cancelled_event.wait(3))
        self.assertIs(self.coordinator.cancelled[0], request)
        self.assertFalse(self.coordinator.closed.is_set())
        self.assertFalse(self.cleaned.is_set())

    def test_explicit_close_closes_coordinator_and_adapter(self):
        self.manager.close_session("agent")
        self.assertTrue(self.coordinator.closed.is_set())
        self.assertTrue(self.adapter.closed.is_set())

    def test_fatal_callback_stops_only_the_matching_live_session(self):
        from companion_cli.hub.manager import Session
        stale = Session("agent", Adapter(), "kiro", status="ready")
        self.assertFalse(self.manager.fail_session(stale, "stale failure"))
        self.assertEqual(self.session.status, "ready")
        self.assertTrue(self.manager.fail_session(self.session, "uncertain launch"))
        self.assertFalse(self.manager.fail_session(self.session, "duplicate failure"))
        self.assertTrue(self.adapter.closed.wait(3))
        self.assertTrue(self.coordinator.closed.wait(3))
        self.assertTrue(self.cleaned.wait(3))
        self.assertEqual(self.session.status, "error")


class TerminalCoordinatorFactoryTests(unittest.TestCase):
    def test_factory_failure_rolls_back_session_before_threads_start(self):
        adapter = Adapter()
        manager = SessionManager()
        def fail(session):
            raise RuntimeError("factory failure")
        with self.assertRaisesRegex(RuntimeError, "factory failure"):
            manager.add("agent", lambda: adapter, provider="kiro", terminal_factory=fail)
        self.assertEqual(manager.sessions, {})
        self.assertTrue(adapter.closed.is_set())
