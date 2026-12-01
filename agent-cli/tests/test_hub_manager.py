"""Concurrent session behavior exercised with isolated provider fixtures."""
import queue
import threading
import time
from types import SimpleNamespace
import unittest

from companion_cli.hub.manager import MAX_PENDING_SESSION_EVENTS, Session, SessionManager


class FakeAdapter:
    def __init__(self, provider):
        self.provider = provider
        self.session_id = "kiro-id" if provider == "kiro" else None
        self.inbox = queue.Queue()
        self.release = threading.Event()
        self.choices = []
        self.messages = []
        self.closed = False

    def start(self):
        return None if self.provider == "kiro" else "codex-id"

    def next_event(self, timeout=None):
        return self.inbox.get(timeout=timeout)

    def prompt(self, text):
        self.messages.append(text)
        self.release.wait(3)
        return {"stopReason": "end_turn"} if self.provider == "kiro" else {"turn": {"id": "turn-1"}}

    def respond_permission(self, request_id, choice):
        self.choices.append((request_id, choice))

    def respond(self, request_id, choice):
        self.choices.append((request_id, choice))

    def respond_input(self, request_id, answers):
        self.choices.append((request_id, answers))

    def close(self):
        self.closed = True
        self.release.set()


def wait_for(predicate):
    end = time.monotonic() + 3
    while time.monotonic() < end:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("timed out waiting for manager state")


class ManagerTests(unittest.TestCase):
    def setUp(self):
        self.manager = SessionManager()
        self.addCleanup(self.manager.close)
        self.kiro = FakeAdapter("kiro")
        self.codex = FakeAdapter("codex")
        self.k = self.manager.add("Kiro", lambda: self.kiro, "kiro")
        self.c = self.manager.add("Codex", lambda: self.codex, "codex")
        wait_for(lambda: self.k.status == "ready" and self.c.status == "ready")
        self.assertEqual(self.k.events.get(timeout=1)["type"], "ready")
        self.assertEqual(self.c.events.get(timeout=1)["type"], "ready")

    def test_large_session_events_disconnect_only_the_overflowing_session(self):
        for index in range(8):
            event = {"type": "provider_event", "message": {"method": "update", "params": {"text": "x" * 900_000}}}
            if not SessionManager._emit(self.k, event):
                break
        else:
            self.fail("Large events should exceed the session byte budget")
        self.assertLess(index, MAX_PENDING_SESSION_EVENTS)
        self.assertEqual(self.k.status, "disconnected")
        self.assertTrue(self.k.closed.is_set())
        self.assertLessEqual(self.k.events._bytes, 4 * 1024 * 1024)
        event = self.k.events.get(timeout=2)
        self.assertEqual(event["type"], "disconnected")
        self.assertIn("overflow", event["reason"])
        self.assertTrue(self.k.events.empty())
        self.assertEqual(self.c.status, "ready")
        self.assertFalse(self.c.closed.is_set())
        wait_for(lambda: self.kiro.closed)

    def test_large_event_overflow_invalidates_pending_approval_without_affecting_another_agent(self):
        self.kiro.inbox.put({"id": 42, "method": "session/request_permission",
                             "params": {"sessionId": "kiro-id", "options": [{"optionId": "yes"}]}})
        wait_for(lambda: 42 in self.k.approvals)
        for _ in range(8):
            self.kiro.inbox.put({"method": "session/update", "params": {"sessionId": "kiro-id", "text": "x" * 900_000}})
        def disconnected_transition_finished():
            # The manager commits status, request invalidation and its terminal
            # event under this lock. Do not observe a half-finished transition.
            with self.k.lock:
                return self.k.status == "disconnected"
        wait_for(disconnected_transition_finished)
        with self.k.lock:
            self.assertEqual(self.k.approvals, {})
        with self.assertRaisesRegex(ValueError, "Unknown or already answered"):
            self.manager.respond_permission("Kiro", 42, "yes")
        self.assertEqual(self.kiro.choices, [])
        event = self.k.events.get(timeout=2)
        self.assertEqual(event["type"], "disconnected")
        self.assertIn("overflow", event["reason"])
        self.manager.send("Codex", "independent")
        wait_for(lambda: self.codex.messages == ["independent"])

    def test_session_queue_preserves_request_identity_and_handles_local_objects(self):
        request = {"id": "request", "params": {"value": "test"}}
        request["self"] = request
        event = {"type": "terminal_approval", "request": request, "local": threading.Event()}
        self.assertTrue(SessionManager._emit(self.k, event))
        self.assertIs(self.k.events.get(timeout=1)["request"], request)
        self.assertEqual(self.k.events._bytes, 0)

    def test_queued_completion_blocks_next_turn_until_consumed(self):
        self.manager.send("Kiro", "first")
        self.kiro.release.set()
        wait_for(lambda: self.k.status == "ready")
        with self.assertRaisesRegex(RuntimeError, "earlier session activity"):
            self.manager.send("Kiro", "second")
        self.assertEqual(self.k.events.get(timeout=1)["type"], "completed")
        self.kiro.release.clear()
        self.manager.send("Kiro", "second")
        wait_for(lambda: self.kiro.messages == ["first", "second"])

    def test_claude_error_result_is_not_reported_as_completed(self):
        adapter = FakeAdapter("claude")
        adapter.prompt = lambda text: {"outcome": "error", "result": {"result": "authentication failed"}}
        session = self.manager.add("Claude", lambda: adapter, "claude")
        self.assertEqual(session.events.get(timeout=2)["type"], "ready")
        self.manager.send("Claude", "work")
        event = session.events.get(timeout=2)
        self.assertEqual(event["type"], "error")
        self.assertEqual(session.status, "error")
        wait_for(lambda: adapter.closed)

    def test_claude_error_without_text_reports_provider_reason(self):
        adapter = FakeAdapter("claude")
        adapter.prompt = lambda text: {"outcome": "error", "result": {"result": None, "terminal_reason": "aborted_streaming"}}
        session = self.manager.add("Claude", lambda: adapter, "claude")
        self.assertEqual(session.events.get(timeout=2)["type"], "ready")
        self.manager.send("Claude", "work")
        event = session.events.get(timeout=2)
        self.assertEqual(event["type"], "error")
        self.assertIn("aborted_streaming", event["message"])

    def test_claude_completed_result_preserves_bounded_final_text(self):
        adapter = FakeAdapter("claude")
        adapter.prompt = lambda text: {"outcome": "completed", "result": {"result": "x" * 100_001}}
        session = self.manager.add("Claude", lambda: adapter, "claude")
        self.assertEqual(session.events.get(timeout=2)["type"], "ready")
        self.manager.send("Claude", "work")
        event = session.events.get(timeout=2)
        self.assertEqual(event["type"], "completed")
        self.assertEqual(len(event["final_text"]), 100_000)
        self.assertTrue(event["final_text_truncated"])

    def test_missing_acp_turn_outcome_is_error_and_closes_provider(self):
        self.kiro.prompt = lambda text: {}
        self.manager.send("Kiro", "work")
        event = self.k.events.get(timeout=2)
        self.assertEqual(event["type"], "error")
        self.assertEqual(self.k.status, "error")
        wait_for(lambda: self.kiro.closed)

    def test_prompt_failure_closes_provider(self):
        def fail_prompt(text):
            raise RuntimeError("provider failure")
        self.kiro.prompt = fail_prompt
        self.manager.send("Kiro", "work")
        self.assertEqual(self.k.events.get(timeout=2)["type"], "error")
        wait_for(lambda: self.kiro.closed)

    def test_codex_failed_turn_is_reported_as_error(self):
        self.manager.send("Codex", "work")
        self.codex.inbox.put({"method": "turn/started", "params": {"threadId": "codex-id", "turn": {"id": "turn-1"}}})
        self.codex.inbox.put({"method": "turn/completed", "params": {"threadId": "codex-id", "turn": {"id": "turn-1", "status": "failed", "error": {"message": "provider failed"}}}})
        wait_for(lambda: self.c.status == "ready")
        events = []
        while not self.c.events.empty():
            events.append(self.c.events.get_nowait())
        self.assertTrue(any(event.get("type") == "error" and event.get("message") == "provider failed" for event in events))
        self.assertFalse(any(event.get("type") == "completed" for event in events))

    def test_codex_in_progress_completion_fails_closed(self):
        self.manager.send("Codex", "work")
        self.codex.inbox.put({"method": "turn/started", "params": {"threadId": "codex-id", "turn": {"id": "turn-1"}}})
        self.codex.inbox.put({"method": "turn/completed", "params": {"threadId": "codex-id", "turn": {"id": "turn-1", "status": "inProgress"}}})
        wait_for(lambda: self.c.status == "error")
        wait_for(lambda: self.codex.closed)
        self.assertFalse(self.c.busy)

    def test_codex_missing_turn_id_fails_closed(self):
        self.codex.prompt = lambda text: {"turn": {}}
        self.manager.send("Codex", "work")
        event = self.c.events.get(timeout=2)
        self.assertEqual(event["type"], "error")
        self.assertIn("outcome is unknown", event["message"])
        wait_for(lambda: self.codex.closed)

    def test_codex_conflicting_started_notification_fails_closed(self):
        self.manager.send("Codex", "work")
        self.codex.release.set()
        wait_for(lambda: self.c.turn_id == "turn-1")
        self.codex.inbox.put({"method": "turn/started", "params": {"threadId": "codex-id", "turn": {"id": "other-turn"}}})
        wait_for(lambda: self.c.status == "error")
        wait_for(lambda: self.codex.closed)
        events = []
        while not self.c.events.empty():
            events.append(self.c.events.get_nowait())
        self.assertTrue(any(event.get("type") == "error" and "conflicting turn IDs" in event.get("message", "") for event in events))
        self.assertFalse(any(event.get("type") == "completed" for event in events))

    def test_codex_started_notification_requires_a_turn_id(self):
        self.manager.send("Codex", "work")
        self.codex.inbox.put({"method": "turn/started", "params": {"threadId": "codex-id", "turn": {"id": ""}}})
        wait_for(lambda: self.c.status == "error")
        wait_for(lambda: self.codex.closed)

    def test_codex_completion_before_start_response_is_matched(self):
        self.manager.send("Codex", "fast task")
        self.codex.inbox.put({"method": "turn/completed", "params": {"threadId": "codex-id", "turn": {"id": "turn-1", "status": "completed"}}})
        wait_for(lambda: self.c.early_completion is not None)
        self.assertTrue(self.c.busy)
        self.codex.release.set()
        wait_for(lambda: self.c.status == "ready")
        events = []
        while not self.c.events.empty():
            events.append(self.c.events.get_nowait())
        self.assertEqual(sum(event.get("type") == "completed" for event in events), 1)

    def test_codex_unmatched_early_completion_cannot_finish_active_turn(self):
        self.manager.send("Codex", "work")
        self.codex.inbox.put({"method": "turn/completed", "params": {"threadId": "codex-id", "turn": {"id": "old-turn", "status": "completed"}}})
        wait_for(lambda: self.c.early_completion is not None)
        self.codex.release.set()
        wait_for(lambda: self.c.turn_id == "turn-1")
        self.assertTrue(self.c.busy)
        self.assertIsNone(self.c.early_completion)
        self.assertFalse(any(event.get("type") == "completed" for event in list(self.c.events.queue)))

    def test_codex_started_event_can_match_early_completion(self):
        self.manager.send("Codex", "fast task")
        self.codex.inbox.put({"method": "turn/completed", "params": {"threadId": "codex-id", "turn": {"id": "turn-1", "status": "completed"}}})
        self.codex.inbox.put({"method": "turn/started", "params": {"threadId": "codex-id", "turn": {"id": "turn-1"}}})
        wait_for(lambda: self.c.status == "ready")
        self.codex.release.set()
        self.assertFalse(self.c.busy)

    def test_start_failure_closes_provider(self):
        adapter = FakeAdapter("kiro")
        def fail_start():
            raise RuntimeError("startup failure")
        adapter.start = fail_start
        session = self.manager.add("bad", lambda: adapter, "kiro")
        self.assertEqual(session.events.get(timeout=2)["type"], "error")
        wait_for(lambda: adapter.closed)

    def test_event_overflow_disconnects_without_claiming_success(self):
        for _ in range(MAX_PENDING_SESSION_EVENTS + 1):
            self.kiro.inbox.put({"method": "session/update", "params": {"sessionId": "kiro-id"}})
        wait_for(lambda: self.kiro.closed)
        event = self.k.events.get(timeout=1)
        self.assertEqual(event["type"], "disconnected")
        self.assertIn("activity was lost", event["reason"])
        self.assertTrue(self.k.events.empty())
        self.assertEqual(self.k.status, "disconnected")
        with self.assertRaises(RuntimeError):
            self.manager.send("Kiro", "work")
        self.manager.send("Codex", "independent")
        wait_for(lambda: self.codex.messages == ["independent"])

    def test_isolated_prompts_and_provider_specific_completion(self):
        self.manager.send("Kiro", "first")
        self.manager.send("Codex", "second")
        wait_for(lambda: self.kiro.messages and self.codex.messages)
        self.assertEqual(self.kiro.messages, ["first"])
        self.assertEqual(self.codex.messages, ["second"])
        self.codex.release.set()
        wait_for(lambda: self.c.turn_id == "turn-1")
        self.assertTrue(self.c.busy)  # acceptance is not completion
        self.codex.inbox.put({"method": "turn/completed", "params": {"threadId": "other", "turn": {"id": "turn-1", "status": "completed"}}})
        time.sleep(0.05)
        self.assertTrue(self.c.busy)
        self.codex.inbox.put({"method": "turn/completed", "params": {"threadId": "codex-id", "turn": {"id": "turn-1", "status": "completed"}}})
        wait_for(lambda: self.c.status == "ready")
        self.assertTrue(self.k.busy)
        self.kiro.release.set()
        wait_for(lambda: self.k.status == "ready")

    def test_foreign_conversation_notifications_are_not_forwarded(self):
        for session, adapter, key, expected in ((self.k, self.kiro, "sessionId", "kiro-id"),
                                                (self.c, self.codex, "threadId", "codex-id")):
            adapter.inbox.put({"method": "session/update", "params": {key: "other", "text": "foreign"}})
            adapter.inbox.put({"method": "session/update", "params": {key: expected, "text": "own"}})
            event = session.events.get(timeout=2)
            self.assertEqual(event["message"]["params"]["text"], "own")
            self.assertTrue(session.events.empty())

    def test_approval_is_scoped_and_never_automatic(self):
        self.kiro.inbox.put({"id": 4, "method": "session/request_permission", "params": {"sessionId": "kiro-id", "options": [{"optionId": "yes"}]}})
        wait_for(lambda: 4 in self.k.approvals)
        self.assertEqual(self.kiro.choices, [])
        with self.assertRaises(ValueError):
            self.manager.respond_permission("Codex", 4, "accept")
        self.manager.respond_permission("Kiro", 4, "yes")
        self.assertEqual(self.kiro.choices, [(4, "yes")])
        with self.assertRaises(ValueError):
            self.manager.respond_permission("Kiro", 4, "yes")

    def test_ambiguous_permission_reply_stops_session_and_cannot_be_retried(self):
        from companion_cli.hub.transport import TransportError
        self.kiro.inbox.put({"id": 4, "method": "session/request_permission", "params": {"sessionId": "kiro-id"}})
        wait_for(lambda: 4 in self.k.approvals)
        def fail_send(request_id, choice):
            raise TransportError("connection lost")
        self.kiro.respond_permission = fail_send
        with self.assertRaisesRegex(TransportError, "delivery is uncertain"):
            self.manager.respond_permission("Kiro", 4, "yes")
        self.assertEqual(self.k.status, "error")
        self.assertEqual(self.k.approvals, {})
        with self.assertRaises(ValueError):
            self.manager.respond_permission("Kiro", 4, "yes")

    def test_late_provider_request_cannot_reopen_failed_session(self):
        adapter = FakeAdapter("kiro")
        session = Session("failed", adapter, "kiro", status="error", session_id="kiro-id")
        adapter.inbox.put({"id": 8, "method": "session/request_permission", "params": {"sessionId": "kiro-id"}})
        SessionManager._events(session)
        self.assertEqual(session.status, "error")
        self.assertEqual(session.approvals, {})
        self.assertTrue(session.events.empty())
        wait_for(lambda: adapter.closed)

    def test_event_processing_failure_stops_session_and_reports_error(self):
        def fail_notification(event):
            raise RuntimeError("invalid provider notification")
        self.kiro.handle_notification = fail_notification
        self.kiro.inbox.put({"method": "session/update", "params": {"sessionId": "kiro-id"}})
        event = self.k.events.get(timeout=2)
        self.assertEqual(event["type"], "error")
        self.assertIn("invalid provider notification", event["message"])
        self.assertEqual(self.k.status, "error")
        wait_for(lambda: self.kiro.closed)

    def test_unsupported_request_reply_failure_stops_session(self):
        from companion_cli.hub.transport import TransportError
        def fail_reply(*args, **kwargs):
            raise TransportError("connection lost")
        self.codex.transport = SimpleNamespace(reply=fail_reply)
        self.codex.inbox.put({"id": "bad", "method": "unsupported", "params": {"threadId": "codex-id"}})
        event = self.c.events.get(timeout=2)
        self.assertEqual(event["type"], "error")
        self.assertIn("connection lost", event["message"])
        self.assertEqual(self.c.status, "error")
        wait_for(lambda: self.codex.closed)

    def test_failed_session_rejects_even_a_stale_permission(self):
        with self.k.lock:
            self.k.status = "error"
            self.k.approvals[8] = {"id": 8, "method": "session/request_permission"}
        with self.assertRaises(ValueError):
            self.manager.respond_permission("Kiro", 8, "yes")
        self.assertEqual(self.kiro.choices, [])

    def test_response_cannot_target_a_replaced_request(self):
        old = {"method": "session/request_permission"}
        replacement = {"method": "session/request_permission"}
        with self.k.lock:
            self.k.approvals[8] = replacement
        with self.assertRaises(ValueError):
            self.manager.respond_permission("Kiro", 8, "yes", expected_request=old)
        self.assertEqual(self.kiro.choices, [])

    def test_failed_session_rejects_even_a_stale_input_request(self):
        with self.c.lock:
            self.c.status = "error"
            self.c.approvals[7] = {"id": 7, "method": "item/tool/requestUserInput"}
        with self.assertRaises(ValueError):
            self.manager.respond_input("Codex", 7, {"q": "answer"})
        self.assertEqual(self.codex.choices, [])

    def test_cancelling_approval_obeys_provider_choices(self):
        self.kiro.inbox.put({"id": 4, "method": "session/request_permission", "params": {"sessionId": "kiro-id"}})
        self.codex.inbox.put({"id": 5, "method": "item/commandExecution/requestApproval", "params": {"threadId": "codex-id", "availableDecisions": ["decline"]}})
        wait_for(lambda: 4 in self.k.approvals and 5 in self.c.approvals)
        self.manager.respond_permission("Kiro", 4, None)
        self.assertEqual(self.kiro.choices, [(4, None)])
        with self.assertRaisesRegex(ValueError, "not offered"):
            self.manager.respond_permission("Codex", 5, "cancel")
        self.assertEqual(self.codex.choices, [])
        self.assertIn(5, self.c.approvals)

    def test_turn_completion_clears_adapter_and_manager_requests(self):
        for name, session, adapter in (("Kiro", self.k, self.kiro), ("Codex", self.c, self.codex)):
            cleared = []
            adapter.clear_pending_requests = lambda: cleared.append(True)
            self.manager.send(name, "work")
            with session.lock:
                session.approvals[9] = {"method": "pending"}
            if name == "Kiro":
                adapter.release.set()
            else:
                adapter.inbox.put({"method": "turn/started", "params": {"threadId": "codex-id", "turn": {"id": "turn-1"}}})
                adapter.inbox.put({"method": "turn/completed", "params": {"threadId": "codex-id", "turn": {"id": "turn-1", "status": "completed"}}})
            wait_for(lambda: session.status == "ready" and cleared)
            self.assertEqual(session.approvals, {})
            self.assertEqual(cleared, [True])

    def test_missing_provider_fails_before_constructing_adapter(self):
        called = []
        with self.assertRaises(ValueError):
            self.manager.add("ambiguous", lambda: called.append(True))
        self.assertEqual(called, [])

    def test_close_one_session_keeps_other_session_available(self):
        self.manager.close_session("Kiro")
        self.assertTrue(self.kiro.closed)
        self.assertNotIn("Kiro", self.manager.sessions)
        self.assertEqual(self.c.status, "ready")
        self.manager.send("Codex", "still available")
        wait_for(lambda: self.codex.messages)
        self.assertEqual(self.codex.messages, ["still available"])

    def test_model_selection_requires_ready_codex_session(self):
        self.codex.set_model = lambda value: self.codex.choices.append(value)
        self.manager.set_model("Codex", "model-example")
        self.assertEqual(self.codex.choices, ["model-example"])
        def unsupported(value):
            raise ValueError("not supported")
        self.kiro.set_model = unsupported
        self.assertTrue(self.manager.set_model("Kiro", "model-example"))
        self.assertEqual(self.k.events.get(timeout=2)["type"], "model_error")
        self.assertEqual(self.k.status, "ready")
        self.manager.send("Codex", "work")
        with self.assertRaises(RuntimeError):
            self.manager.set_model("Codex", "other")

    def test_acp_model_change_waits_for_confirmation_without_blocking_other_sessions(self):
        entered = threading.Event()
        release = threading.Event()
        def slow_change(value):
            entered.set()
            release.wait(3)
        self.kiro.set_model = slow_change
        self.assertTrue(self.manager.set_model("Kiro", "m2"))
        self.assertTrue(entered.wait(1))
        with self.assertRaises(RuntimeError):
            self.manager.send("Kiro", "too early")
        self.manager.send("Codex", "other session")
        wait_for(lambda: self.codex.messages == ["other session"])
        release.set()
        event = self.k.events.get(timeout=2)
        self.assertEqual(event, {"type": "model_changed", "model": "m2", "provider": "kiro"})
        self.assertEqual(self.k.status, "ready")

    def test_uncertain_acp_model_change_blocks_further_prompts(self):
        from companion_cli.hub.transport import TransportError
        def uncertain(value):
            raise TransportError("outcome may be unknown")
        self.kiro.set_model = uncertain
        self.manager.set_model("Kiro", "m2")
        self.assertEqual(self.k.events.get(timeout=2)["type"], "model_error")
        self.assertEqual(self.k.status, "error")
        with self.assertRaises(RuntimeError):
            self.manager.send("Kiro", "do not send")

    def test_model_update_before_barrier_prevents_false_confirmation(self):
        from companion_cli.hub.transport import TransportError
        adapter = FakeAdapter("kiro")
        adapter.transport = SimpleNamespace(events=adapter.inbox)
        adapter.current_model = "m2"
        adapter.set_model = lambda value: adapter.inbox.put({"method": "session/update", "params": {"sessionId": "kiro-id", "model": "m1"}})
        adapter.handle_notification = lambda message: setattr(adapter, "current_model", message["params"]["model"])
        def check_model(value):
            if adapter.current_model != value:
                raise TransportError("settings changed during confirmation")
        adapter.assert_model = check_model
        session = self.manager.add("Config", lambda: adapter, "kiro")
        self.assertEqual(session.events.get(timeout=2)["type"], "ready")
        self.manager.set_model("Config", "m2")
        self.assertEqual(session.events.get(timeout=2)["type"], "provider_event")
        error = session.events.get(timeout=2)
        self.assertEqual(error["type"], "model_error")
        self.assertIn("settings changed", error["message"])
        self.assertEqual(session.status, "error")

    def test_acp_model_snapshot_is_reported_without_starting_a_turn(self):
        self.kiro.list_models = lambda: {"models": [{"id": "m1"}], "source": "startup"}
        self.manager.list_models("Kiro")
        event = self.k.events.get(timeout=2)
        self.assertEqual(event["type"], "models")
        self.assertEqual(event["result"]["models"][0]["id"], "m1")
        self.assertEqual(self.kiro.messages, [])

    def test_claude_model_snapshot_is_reported_without_starting_a_turn(self):
        adapter = FakeAdapter("claude")
        adapter.list_models = lambda: {"models": [{"id": "provider-model"}], "source": "startup"}
        session = self.manager.add("Claude", lambda: adapter, "claude")
        self.assertEqual(session.events.get(timeout=2)["type"], "ready")
        self.manager.list_models("Claude")
        event = session.events.get(timeout=2)
        self.assertEqual(event["type"], "models")
        self.assertEqual(event["result"]["models"][0]["id"], "provider-model")
        self.assertEqual(adapter.messages, [])

    def test_claude_model_change_waits_for_provider_acceptance(self):
        adapter = FakeAdapter("claude")
        entered, release = threading.Event(), threading.Event()
        def set_model(model):
            entered.set()
            release.wait(2)
            adapter.choices.append(model)
        adapter.set_model = set_model
        session = self.manager.add("Claude", lambda: adapter, "claude")
        self.assertEqual(session.events.get(timeout=2)["type"], "ready")
        self.assertTrue(self.manager.set_model("Claude", "sonnet"))
        self.assertTrue(entered.wait(1))
        self.assertEqual(session.status, "configuring")
        with self.assertRaises(RuntimeError):
            self.manager.send("Claude", "wait")
        release.set()
        event = session.events.get(timeout=2)
        self.assertEqual(event, {"type": "model_changed", "model": "sonnet", "provider": "claude"})
        self.assertEqual(session.status, "ready")
        self.assertEqual(adapter.choices, ["sonnet"])

    def test_slow_cancellation_does_not_block_another_session(self):
        entered = threading.Event()
        release = threading.Event()

        def slow_interrupt(turn_id):
            entered.set()
            release.wait(3)

        self.codex.interrupt = slow_interrupt
        self.manager.send("Codex", "long task")
        self.codex.inbox.put({"method": "turn/started", "params": {"threadId": "codex-id", "turn": {"id": "turn-1"}}})
        wait_for(lambda: self.c.turn_id == "turn-1")
        self.manager.cancel("Codex")
        self.assertTrue(entered.wait(1))
        with self.assertRaises(RuntimeError):
            self.manager.cancel("Codex")
        self.manager.send("Kiro", "independent task")
        wait_for(lambda: self.kiro.messages)
        self.assertEqual(self.kiro.messages, ["independent task"])
        self.assertTrue(self.c.busy)
        release.set()

    def test_late_session_cancel_cannot_reach_a_new_turn(self):
        entered, release_cancel = threading.Event(), threading.Event()
        def slow_cancel():
            entered.set()
            release_cancel.wait(3)
        self.kiro.cancel = slow_cancel
        try:
            self.manager.send("Kiro", "first task")
            self.manager.cancel("Kiro")
            self.assertTrue(entered.wait(1))
            self.kiro.release.set()
            wait_for(lambda: self.k.status == "ready")
            self.assertEqual(self.k.events.get(timeout=1)["type"], "completed")
            with self.assertRaises(RuntimeError):
                self.manager.send("Kiro", "second task")
            with self.assertRaisesRegex(RuntimeError, "cancellation"):
                self.manager.set_model("Kiro", "example")
            with self.assertRaisesRegex(RuntimeError, "cancellation"):
                self.manager.list_models("Kiro")
            self.manager.send("Codex", "other session")
            release_cancel.set()
            wait_for(lambda: not self.k.cancel_in_flight)
            self.kiro.release.clear()
            self.manager.send("Kiro", "second task")
            wait_for(lambda: self.kiro.messages == ["first task", "second task"])
        finally:
            release_cancel.set()

    def test_stale_cancel_worker_does_not_send_interrupt(self):
        calls = []
        self.kiro.cancel = lambda: calls.append(True)
        self.k.cancel_in_flight = True
        SessionManager._cancel(self.k, "kiro", None, self.k.generation)
        self.assertEqual(calls, [])
        self.assertFalse(self.k.cancel_in_flight)

    def test_disconnect_stays_disconnected_when_prompt_returns(self):
        self.manager.send("Kiro", "work")
        self.kiro.inbox.put({"method": "cofai/transport_closed", "params": {"reason": "lost"}})
        wait_for(lambda: self.k.status == "disconnected")
        self.kiro.release.set()
        time.sleep(0.05)
        self.assertEqual(self.k.status, "disconnected")
        with self.assertRaises(RuntimeError):
            self.manager.send("Kiro", "retry")

    def test_startup_error_does_not_overwrite_an_observed_disconnect(self):
        adapter = FakeAdapter("kiro")
        disconnected = threading.Event()
        original_next = adapter.next_event

        def next_event(timeout=None):
            event = original_next(timeout)
            if event.get("method") == "cofai/transport_closed":
                disconnected.set()
            return event

        def start():
            adapter.inbox.put({"method": "cofai/transport_closed", "params": {"reason": "home unavailable"}})
            self.assertTrue(disconnected.wait(2))
            # Let the manager process the disconnect before startup fails.
            wait_for(lambda: self.manager.sessions["Startup"].status == "disconnected")
            raise RuntimeError("Provider connection closed")

        adapter.next_event = next_event
        adapter.start = start
        session = self.manager.add("Startup", lambda: adapter, "kiro")
        wait_for(lambda: session.status == "disconnected")
        time.sleep(0.05)
        self.assertEqual(session.status, "disconnected")

    def test_startup_failure_clears_outstanding_approvals(self):
        adapter = FakeAdapter("codex")
        entered = threading.Event()
        release = threading.Event()
        def failing_start():
            entered.set()
            release.wait(2)
            raise RuntimeError("resume failed")
        adapter.start = failing_start
        session = self.manager.add("FailedResume", lambda: adapter, "codex")
        self.assertTrue(entered.wait(1))
        with session.lock:
            session.approvals[8] = {"method": "item/commandExecution/requestApproval"}
        release.set()
        wait_for(lambda: session.status == "error")
        with self.assertRaises(ValueError):
            self.manager.respond_permission("FailedResume", 8, "accept")
        self.assertEqual(adapter.choices, [])

    def test_early_completion_does_not_get_overwritten_by_late_response(self):
        self.manager.send("Codex", "work")
        self.codex.inbox.put({"method": "turn/started", "params": {"threadId": "codex-id", "turn": {"id": "turn-1"}}})
        self.codex.inbox.put({"method": "turn/completed", "params": {"threadId": "codex-id", "turn": {"id": "turn-1", "status": "completed"}}})
        wait_for(lambda: self.c.status == "ready")
        self.codex.release.set()
        time.sleep(0.05)
        self.assertEqual(self.c.status, "ready")
        self.assertFalse(self.c.busy)

    def test_input_request_requires_answers_and_cannot_be_approved_as_tool(self):
        self.codex.inbox.put({"id": 7, "method": "item/tool/requestUserInput", "params": {"threadId": "codex-id", "questions": [{"id": "q"}]}})
        wait_for(lambda: 7 in self.c.approvals)
        with self.assertRaises(ValueError):
            self.manager.respond_permission("Codex", 7, "accept")
        self.assertEqual(self.codex.choices, [])
        self.manager.respond_input("Codex", 7, {"q": "answer"})
        self.assertEqual(self.codex.choices, [(7, {"q": "answer"})])
        with self.assertRaises(ValueError):
            self.manager.respond_input("Codex", 7, {"q": "again"})

    def test_ambiguous_input_reply_stops_session(self):
        from companion_cli.hub.transport import TransportError
        self.codex.inbox.put({"id": 7, "method": "item/tool/requestUserInput", "params": {"threadId": "codex-id", "questions": [{"id": "q"}]}})
        wait_for(lambda: 7 in self.c.approvals)
        def fail_send(request_id, answers):
            raise TransportError("connection lost")
        self.codex.respond_input = fail_send
        with self.assertRaisesRegex(TransportError, "delivery is uncertain"):
            self.manager.respond_input("Codex", 7, {"q": "answer"})
        self.assertEqual(self.c.status, "error")
        self.assertEqual(self.c.approvals, {})
        with self.assertRaises(ValueError):
            self.manager.respond_input("Codex", 7, {"q": "again"})

    def test_resolved_approval_cannot_be_answered_later(self):
        self.codex.inbox.put({"id": 9, "method": "item/commandExecution/requestApproval", "params": {"threadId": "codex-id"}})
        wait_for(lambda: 9 in self.c.approvals)
        self.codex.inbox.put({"method": "serverRequest/resolved", "params": {"threadId": "codex-id", "requestId": 9}})
        wait_for(lambda: 9 not in self.c.approvals)
        with self.assertRaises(ValueError):
            self.manager.respond_permission("Codex", 9, "accept")

    def test_kiro_final_update_is_forwarded_before_completion(self):
        started = threading.Event()
        unblock = threading.Event()
        adapter = FakeAdapter("kiro")
        adapter.transport = SimpleNamespace(events=adapter.inbox)
        original_next = adapter.next_event

        def delayed_next(timeout=None):
            event = original_next(timeout=timeout)
            if event.get("method") == "session/update":
                started.set()
                unblock.wait(3)
            return event

        adapter.next_event = delayed_next
        session = self.manager.add("Ordered", lambda: adapter, "kiro")
        wait_for(lambda: session.status == "ready")
        session.events.get(timeout=1)  # ready
        self.manager.send("Ordered", "work")
        adapter.inbox.put({"method": "session/update", "params": {"text": "final"}})
        self.assertTrue(started.wait(1))
        adapter.release.set()
        time.sleep(0.05)
        self.assertTrue(session.busy)
        self.assertTrue(session.events.empty())
        unblock.set()
        self.assertEqual(session.events.get(timeout=2)["message"]["method"], "session/update")
        self.assertEqual(session.events.get(timeout=2)["type"], "completed")
        self.assertEqual(session.status, "ready")

    def test_replay_events_are_forwarded_before_session_becomes_ready(self):
        entered = threading.Event()
        unblock = threading.Event()
        adapter = FakeAdapter("kiro")
        adapter.transport = SimpleNamespace(events=adapter.inbox)
        original_next = adapter.next_event

        def start_with_replay():
            adapter.inbox.put({"method": "session/update", "params": {"text": "prior message"}})
            return None

        def delayed_next(timeout=None):
            event = original_next(timeout=timeout)
            if event.get("method") == "session/update":
                entered.set()
                unblock.wait(3)
            return event

        adapter.start = start_with_replay
        adapter.next_event = delayed_next
        session = self.manager.add("Replay", lambda: adapter, "kiro")
        self.assertTrue(entered.wait(1))
        self.assertEqual(session.status, "starting")
        with self.assertRaises(RuntimeError):
            self.manager.send("Replay", "too early")
        unblock.set()
        self.assertTrue(session.events.get(timeout=2)["replay"])
        self.assertEqual(session.events.get(timeout=2)["type"], "ready")
