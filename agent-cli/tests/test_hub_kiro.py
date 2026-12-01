"""ACP lifecycle and permission behavior without network or credentials."""
import queue
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from companion_cli.hub.kiro import KiroSession
from companion_cli.hub.transport import TransportError


class FakeTransport:
    def __init__(self, argv, cwd, *, env_overrides=None, transport="environment", rust_service=None):
        self.argv, self.cwd = argv, cwd
        self.env_overrides = dict(env_overrides or {})
        self.transport_choice, self.rust_service = transport, rust_service
        self.events = queue.Queue()
        self.calls = []
        self.replies = []
        self.closed = False

    def start(self):
        self.calls.append(("start",))

    def request(self, method, params, **kwargs):
        self.calls.append((method, params))
        if kwargs.get("on_sent") is not None:
            kwargs["on_sent"]()
        return {
            "initialize": {"protocolVersion": 1, "agentCapabilities": {"loadSession": True}},
            "session/new": {"sessionId": "session-1"},
            "session/load": {},
            "session/prompt": {"stopReason": "end_turn"},
        }[method]

    def notify(self, method, params):
        self.calls.append((method, params))

    def reply(self, request_id, **kwargs):
        self.replies.append((request_id, kwargs))

    def close(self):
        self.closed = True


class KiroSessionTests(unittest.TestCase):
    def test_multiple_images_preserve_order_and_require_capability(self):
        from companion_cli.hub.image_input import ImagePrompt
        images = [{'mimeType': 'image/png', 'data': 'first'},
                  {'mimeType': 'image/jpeg', 'data': 'second'}]
        prompt = ImagePrompt('Compare images', images)
        with self.assertRaisesRegex(ValueError, 'does not advertise'):
            self.session.prompt(prompt)
        self.session.capabilities['promptCapabilities'] = {'image': True}
        self.session.prompt(prompt)
        self.assertEqual(self.session.transport.calls[-1][1]['prompt'], [
            {'type': 'text', 'text': 'Compare images'},
            *[{'type': 'image', **image} for image in images],
        ])

    def test_jpeg_mime_and_bytes_survive_provider_handoff(self):
        from companion_cli.hub.image_input import ImagePrompt
        self.session.capabilities['promptCapabilities'] = {'image': True}
        self.session.prompt(ImagePrompt('Review photo', {'mimeType': 'image/jpeg', 'data': '/9j/'}))
        self.assertEqual(self.session.transport.calls[-1][1]['prompt'], [
            {'type': 'text', 'text': 'Review photo'},
            {'type': 'image', 'mimeType': 'image/jpeg', 'data': '/9j/'},
        ])

    def test_image_is_a_content_block_only_when_advertised(self):
        from companion_cli.hub.image_input import ImagePrompt
        prompt = ImagePrompt('Describe this', {'mimeType': 'image/png', 'data': 'aGVsbG8='})
        with self.assertRaisesRegex(ValueError, 'does not advertise'):
            self.session.prompt(prompt)
        self.assertFalse(any(call[0] == 'session/prompt' for call in self.session.transport.calls))
        self.session.capabilities['promptCapabilities'] = {'image': True}
        self.session.prompt(prompt)
        self.assertEqual(self.session.transport.calls[-1][1]['prompt'], [
            {'type': 'text', 'text': 'Describe this'},
            {'type': 'image', 'mimeType': 'image/png', 'data': 'aGVsbG8='},
        ])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.patch = patch("companion_cli.hub.kiro.provider_process", FakeTransport)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.session = KiroSession("kiro-cli", Path(self.temp.name), agent="reviewer")
        self.session.start()
        self.addCleanup(self.session.close)

    def test_start_prompt_and_cancel_use_same_session(self):
        self.assertEqual(self.session.transport.argv, ["kiro-cli", "acp", "--agent", "reviewer"])
        self.assertEqual(self.session.session_id, "session-1")
        self.assertEqual(self.session.prompt("Hello"), {"stopReason": "end_turn"})
        self.assertEqual(self.session.transport.calls[-1], ("session/prompt", {
            "sessionId": "session-1", "prompt": [{"type": "text", "text": "Hello"}],
        }))
        self.assertFalse(self.session.cancel())
        self.assertEqual(self.session.transport.calls[-1][0], "session/prompt")

    def test_explicit_transport_selection_reaches_provider_factory(self):
        service = Path(self.temp.name) / "service.exe"
        session = KiroSession("kiro-cli", Path(self.temp.name), transport="rust", rust_service=service)
        self.addCleanup(session.close)
        self.assertEqual(session.transport.transport_choice, "rust")
        self.assertEqual(session.transport.rust_service, service)

    def test_cancel_waits_for_prompt_write_and_never_targets_a_finished_turn(self):
        entered, allow_write, sent, finish = (threading.Event() for _ in range(4))
        calls = []
        class DelayedTransport:
            def request(self, method, params, *, timeout, on_sent):
                entered.set()
                self_test.assertTrue(allow_write.wait(3))
                calls.append('prompt-written')
                on_sent()
                sent.set()
                self_test.assertTrue(finish.wait(3))
                return {'stopReason': 'cancelled'}
            def notify(self, method, params): calls.append('cancel-written')
            def close(self): pass
        self_test = self
        self.session.transport = DelayedTransport()
        self.session.prepare_prompt()
        prompt = threading.Thread(target=lambda: self.session.prompt('work'), daemon=True)
        cancellation = threading.Thread(target=self.session.cancel, daemon=True)
        prompt.start()
        self.assertTrue(entered.wait(1))
        cancellation.start()
        time.sleep(.05)
        self.assertEqual(calls, [])
        allow_write.set()
        self.assertTrue(sent.wait(1))
        cancellation.join(2)
        self.assertEqual(calls, ['prompt-written', 'cancel-written'])
        finish.set()
        prompt.join(2)
        self.assertFalse(prompt.is_alive())
        self.assertFalse(self.session.cancel())
        self.assertEqual(calls, ['prompt-written', 'cancel-written'])

    def test_cancel_is_not_sent_when_pending_prompt_write_fails(self):
        entered, fail_write = threading.Event(), threading.Event()
        calls, errors = [], []
        class FailedTransport:
            def request(self, method, params, *, timeout, on_sent):
                entered.set()
                fail_write.wait(3)
                raise TransportError('write failed')
            def notify(self, method, params): calls.append(method)
            def close(self): pass
        self.session.transport = FailedTransport()
        self.session.prepare_prompt()
        def prompt():
            try: self.session.prompt('work')
            except TransportError as error: errors.append(error)
        worker = threading.Thread(target=prompt, daemon=True)
        cancellation = threading.Thread(target=self.session.cancel, daemon=True)
        worker.start()
        self.assertTrue(entered.wait(1))
        cancellation.start()
        fail_write.set()
        worker.join(2)
        cancellation.join(2)
        self.assertTrue(errors)
        self.assertFalse(cancellation.is_alive())
        self.assertEqual(calls, [])

    def test_custom_acp_launch_arguments_are_passed_without_shell(self):
        custom = KiroSession("custom-agent", Path(self.temp.name), launch_args=("serve-acp", "--stdio"))
        self.assertEqual(custom.transport.argv, ["custom-agent", "serve-acp", "--stdio"])

    def test_model_list_uses_only_valid_startup_data(self):
        with self.assertRaisesRegex(ValueError, "did not supply"):
            self.session.list_models()
        for resumed in (False, True):
            session = KiroSession("kiro-cli", Path(self.temp.name), resume_id="saved-1" if resumed else None)
            response = {"models": {"currentModelId": "m1", "availableModels": [{"modelId": "m1", "name": "First"}]}}
            if not resumed:
                response["sessionId"] = "new-1"
            initialization = {"protocolVersion": 1, "agentCapabilities": {"loadSession": True}}
            with patch.object(session.transport, "request", side_effect=[initialization, response]):
                session.start()
            self.assertEqual(session.list_models(), {"models": [{"id": "m1", "name": "First"}],
                                                     "current": "m1", "source": "startup", "has_more": False})
            session.close()
        self.session._remember_models({"models": {"availableModels": [{"modelId": "m1"}]}})
        with self.assertRaisesRegex(ValueError, "did not supply"):
            self.session.list_models()

    def test_model_change_requires_advertised_option_and_confirmation(self):
        options = [{"id": "model", "category": "model", "type": "select", "currentValue": "m1",
                    "options": [{"value": "m1", "name": "First"},
                                {"group": "other", "options": [{"value": "m2", "name": "Second"}]}]}]
        self.session._remember_models({"configOptions": options})
        self.assertEqual([item["id"] for item in self.session.list_models()["models"]], ["m1", "m2"])
        with patch.object(self.session.transport, "request") as request:
            with self.assertRaisesRegex(ValueError, "not offered"):
                self.session.set_model("unlisted")
            request.assert_not_called()
            confirmed = [{**options[0], "currentValue": "m2"}]
            request.return_value = {"configOptions": confirmed}
            self.session.set_model("m2")
            request.assert_called_once_with("session/set_config_option", {"sessionId": "session-1", "configId": "model", "value": "m2"})
            self.assertEqual(self.session.list_models()["current"], "m2")
            request.return_value = {"configOptions": options}
            with self.assertRaisesRegex(TransportError, "did not confirm"):
                self.session.set_model("m2")

    def test_conflicting_model_update_prevents_false_confirmation(self):
        option = {"id": "model", "category": "model", "type": "select", "currentValue": "m1",
                  "options": [{"value": "m1", "name": "First"}, {"value": "m2", "name": "Second"}]}
        self.session._remember_models({"configOptions": [option]})
        def conflict(method, params):
            self.session.transport.events.put({"method": "session/update", "params": {"sessionId": "session-1",
                "update": {"sessionUpdate": "config_option_update", "configOptions": [option]}}})
            self.session.handle_notification(self.session.next_event(timeout=1))
            return {"configOptions": [{**option, "currentValue": "m2"}]}
        with patch.object(self.session.transport, "request", side_effect=conflict):
            with self.assertRaisesRegex(TransportError, "changed during confirmation"):
                self.session.set_model("m2")
        self.assertEqual(self.session.list_models()["current"], "m1")
        self.assertEqual(self.session.list_models()["source"], "update")

    def test_permission_requires_explicit_offered_choice(self):
        request = {"id": 42, "method": "session/request_permission", "params": {
            "sessionId": "session-1", "options": [{"optionId": "allow_once", "name": "Allow once"}],
        }}
        self.session.transport.events.put(request)
        self.assertEqual(self.session.next_event(timeout=1), request)
        self.assertEqual(self.session.transport.replies, [])
        with self.assertRaisesRegex(ValueError, "ACP provider"):
            self.session.respond_permission(42, "invented")
        self.session.respond_permission(42, "allow_once")
        self.assertEqual(self.session.transport.replies, [(42, {"result": {
            "outcome": {"outcome": "selected", "optionId": "allow_once"},
        }})])
        with self.assertRaises(ValueError):
            self.session.respond_permission(42, "allow_once")

    def test_provider_withdraws_pending_permission(self):
        request = {"id": 42, "method": "session/request_permission", "params": {
            "sessionId": "session-1", "options": [{"optionId": "allow"}]}}
        self.session.transport.events.put(request)
        self.session.next_event(timeout=1)
        self.session.transport.events.put({"method": "$/cancel_request", "params": {"requestId": 42}})
        cancellation = self.session.next_event(timeout=1)
        self.assertIs(cancellation["_cancelled_permission_request"], request)
        with self.assertRaises(ValueError):
            self.session.respond_permission(42, "allow")
        self.assertEqual(self.session.transport.replies, [])

    def test_late_cancellation_for_reused_permission_id_is_ambiguous(self):
        request = {"id": 42, "method": "session/request_permission", "params": {
            "sessionId": "session-1", "options": [{"optionId": "allow"}]}}
        self.session.transport.events.put(request)
        self.session.next_event(timeout=1)
        self.session.respond_permission(42, "allow")
        self.session.transport.events.put(dict(request))
        self.session.next_event(timeout=1)
        self.session.transport.events.put({"method": "$/cancel_request", "params": {"requestId": 42}})
        with self.assertRaisesRegex(TransportError, "ambiguous"):
            self.session.next_event(timeout=1)

    def test_manager_removes_exact_withdrawn_permission_without_reply(self):
        from companion_cli.hub.manager import SessionManager
        manager = SessionManager()
        with patch.object(self.session, 'start', return_value='session-1'):
            live = manager.add('one', lambda: self.session, provider='kiro')
            def wait_for(predicate):
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    if predicate(): return
                    time.sleep(.01)
                self.fail(f'Timed out; state={live.status}, approvals={live.approvals}')
            try:
                wait_for(lambda: live.status == 'ready')
                request = {'id': 42, 'method': 'session/request_permission', 'params': {
                    'sessionId': 'session-1', 'options': [{'optionId': 'allow'}]}}
                self.session.transport.events.put(request)
                wait_for(lambda: live.approvals.get(42) is request)
                self.session.transport.events.put({'method': '$/cancel_request', 'params': {'requestId': 42}})
                wait_for(lambda: 42 not in live.approvals)
                with self.assertRaises(ValueError):
                    manager.respond_permission('one', 42, 'allow', expected_request=request)
                self.assertEqual(self.session.transport.replies, [])
                self.assertEqual(live.status, 'ready')
                self.assertTrue(any(event.get('type') == 'permission_withdrawn' for event in list(live.events.queue)))
            finally:
                manager.close()

    def test_late_cancellation_for_reused_terminal_id_is_ambiguous(self):
        adapter = KiroSession('kiro-cli', Path(self.temp.name), terminal_capability=True)
        adapter.start()
        self.addCleanup(adapter.close)
        first = {'id': 9, 'method': 'terminal/output', 'params': {'sessionId': 'session-1'}}
        second = {'id': 9, 'method': 'terminal/kill', 'params': {'sessionId': 'session-1'}}
        adapter.transport.events.put(first)
        adapter.next_event(timeout=1)
        adapter.respond_terminal(9, first, result={})
        adapter.transport.events.put(second)
        adapter.next_event(timeout=1)
        adapter.transport.events.put({'method': '$/cancel_request', 'params': {'requestId': 9}})
        with self.assertRaisesRegex(TransportError, 'ambiguous'):
            adapter.next_event(timeout=1)

    def test_retired_cancellation_allows_unambiguous_permission_reuse(self):
        request = {'id': 42, 'method': 'session/request_permission', 'params': {
            'sessionId': 'session-1', 'options': [{'optionId': 'allow'}]}}
        cancel = {'method': '$/cancel_request', 'params': {'requestId': 42}}
        self.session.transport.events.put(request)
        self.session.next_event(timeout=1)
        self.session.respond_permission(42, 'allow')
        self.session.transport.events.put(cancel)
        self.assertEqual(self.session.next_event(timeout=1)['method'], 'cofai/retired_request_resolved')
        replacement = dict(request)
        self.session.transport.events.put(replacement)
        self.session.next_event(timeout=1)
        self.session.transport.events.put(cancel)
        self.assertIs(self.session.next_event(timeout=1)['_cancelled_permission_request'], replacement)

    def test_cancellation_tracking_capacity_fails_closed_without_blocking_cleanup(self):
        self.session._retired_requests = {index.to_bytes(32, 'big'): 1 for index in range(16_384)}
        request = {'id': 42, 'method': 'session/request_permission', 'params': {
            'sessionId': 'session-1', 'options': [{'optionId': 'allow'}]}}
        self.session.transport.events.put(request)
        self.session.next_event(timeout=1)
        self.session.clear_pending_requests()
        self.assertTrue(self.session._retired_overflow)
        self.session.transport.events.put(request)
        self.session.next_event(timeout=1)
        self.session.transport.events.put({'method': '$/cancel_request', 'params': {'requestId': 42}})
        with self.assertRaisesRegex(TransportError, 'ambiguous'):
            self.session.next_event(timeout=1)
        self.session.clear_pending_requests()

    def test_expired_permission_id_can_be_reused_after_cleanup(self):
        request = {"id": 42, "method": "session/request_permission", "params": {
            "sessionId": "session-1", "options": [{"optionId": "allow"}],
        }}
        self.session.transport.events.put(request)
        self.session.next_event(timeout=1)
        self.session.clear_pending_requests()
        with self.assertRaises(ValueError):
            self.session.respond_permission(42, "allow")
        self.session.transport.events.put(request)
        self.assertEqual(self.session.next_event(timeout=1), request)

    def test_permission_can_be_cancelled_without_selecting_an_option(self):
        request = {"id": 42, "method": "session/request_permission", "params": {
            "sessionId": "session-1", "options": [{"optionId": "allow"}],
        }}
        self.session.transport.events.put(request)
        self.session.next_event(timeout=1)
        self.session.respond_permission(42, None)
        self.assertEqual(self.session.transport.replies, [(42, {"result": {"outcome": {"outcome": "cancelled"}}})])

    def test_unknown_request_is_rejected_and_not_executed(self):
        self.session.transport.events.put({"id": "x", "method": "fs/write_text_file", "params": {}})
        self.assertEqual(self.session.next_event(timeout=1)["method"], "cofai/unsupported_request")
        self.assertEqual(self.session.transport.replies[0][1]["error"]["code"], -32601)

    def test_terminal_callbacks_require_opt_in_and_are_session_scoped(self):
        request = {"id": 7, "method": "terminal/create", "params": {"sessionId": "session-1", "command": "echo"}}
        self.session.transport.events.put(request)
        self.assertEqual(self.session.next_event(timeout=1)["method"], "cofai/unsupported_request")
        self.assertEqual(self.session.transport.replies[-1][1]["error"]["code"], -32601)

        adapter = KiroSession("kiro-cli", Path(self.temp.name), terminal_capability=True)
        adapter.start()
        self.addCleanup(adapter.close)
        self.assertEqual(adapter.transport.calls[1][1]["clientCapabilities"], {"terminal": True})
        adapter.transport.events.put({**request, "params": {"sessionId": "other"}})
        self.assertEqual(adapter.next_event(timeout=1)["method"], "cofai/unsupported_request")
        self.assertEqual(adapter.transport.replies[-1][1]["error"]["code"], -32602)
        adapter.transport.events.put(request)
        self.assertEqual(adapter.next_event(timeout=1), request)
        with self.assertRaises(ValueError):
            adapter.respond_terminal(7, dict(request), result={})
        adapter.respond_terminal(7, request, result={"terminalId": "1"})
        with self.assertRaises(ValueError):
            adapter.respond_terminal(7, request, result={})

    def test_kiro_terminal_input_is_not_advertised_or_accepted(self):
        adapter = KiroSession("kiro-cli", Path(self.temp.name), terminal_capability=True)
        adapter.start()
        self.addCleanup(adapter.close)
        capabilities = adapter.transport.calls[1][1]["clientCapabilities"]
        self.assertEqual(capabilities, {"terminal": True})
        request = {"id": "write-1", "method": "_kiro/terminal/write", "params": {
            "sessionId": "session-1", "terminalId": "1", "input": "fixture-private-input",
        }}
        adapter.transport.events.put(request)
        event = adapter.next_event(timeout=1)
        self.assertEqual(event["method"], "cofai/unsupported_request")
        self.assertNotIn("fixture-private-input", str(event))
        self.assertEqual(adapter.transport.replies[-1][1]["error"]["code"], -32601)

    def test_kiro_input_capability_requires_explicit_opt_in_and_tracks_request(self):
        with self.assertRaises(ValueError):
            KiroSession("kiro-cli", Path(self.temp.name), terminal_input=True)
        adapter = KiroSession("kiro-cli", Path(self.temp.name), terminal_capability=True, terminal_input=True)
        adapter.start()
        self.addCleanup(adapter.close)
        self.assertEqual(adapter.transport.calls[1][1]["clientCapabilities"],
                         {"terminal": True, "_meta": {"kiro": {"terminalInput": True}}})
        request = {"id": "write", "method": "_kiro/terminal/write", "params": {
            "sessionId": "session-1", "terminalId": "1", "input": "secret"}}
        adapter.transport.events.put({**request, "params": {**request["params"], "sessionId": "other"}})
        self.assertEqual(adapter.next_event(timeout=1)["method"], "cofai/unsupported_request")
        self.assertEqual(adapter.transport.replies[-1][1]["error"]["code"], -32602)
        adapter.transport.events.put(request)
        self.assertIs(adapter.next_event(timeout=1), request)
        with self.assertRaises(ValueError):
            adapter.respond_terminal("write", dict(request), result={})
        adapter.respond_terminal("write", request, result={})

    def test_terminal_cancel_and_duplicate_ids_are_fail_closed(self):
        adapter = KiroSession("kiro-cli", Path(self.temp.name), terminal_capability=True)
        adapter.start()
        self.addCleanup(adapter.close)
        request = {"id": 8, "method": "terminal/create", "params": {"sessionId": "session-1"}}
        adapter.transport.events.put(request)
        adapter.next_event(timeout=1)
        adapter.transport.events.put({"id": 8, "method": "unrecognized", "params": {}})
        with self.assertRaisesRegex(TransportError, "reused"):
            adapter.next_event(timeout=1)
        adapter.transport.events.put({"method": "$/cancel_request", "params": {"requestId": 8}})
        cancelled = adapter.next_event(timeout=1)
        self.assertIs(cancelled["_cancelled_terminal_request"], request)
        self.assertTrue(adapter.terminal_request_cancelled(request))
        with self.assertRaises(ValueError):
            adapter.respond_terminal(8, request, result={})
        replacement = dict(request)
        replacement.pop("_cofai_terminal_cancelled")
        adapter.transport.events.put(replacement)
        adapter.next_event(timeout=1)
        self.assertFalse(adapter.terminal_request_cancelled(replacement))
        with self.assertRaises(ValueError):
            adapter.respond_terminal(8, request, result={})
        adapter.clear_pending_requests()
        with self.assertRaises(ValueError):
            adapter.respond_terminal(8, replacement, result={})

    def test_turn_cleanup_cancels_pending_create_but_preserves_background_wait(self):
        adapter = KiroSession("kiro-cli", Path(self.temp.name), terminal_capability=True)
        adapter.start()
        self.addCleanup(adapter.close)
        create = {"id": 1, "method": "terminal/create", "params": {"sessionId": "session-1"}}
        wait = {"id": 2, "method": "terminal/wait_for_exit", "params": {"sessionId": "session-1"}}
        for event in (create, wait):
            adapter.transport.events.put(event)
            adapter.next_event(timeout=1)
        self.assertEqual(adapter.clear_turn_requests(), [create])
        self.assertTrue(adapter.terminal_request_cancelled(create))
        with self.assertRaises(ValueError):
            adapter.respond_terminal(1, create, result={})
        adapter.respond_terminal(2, wait, result={"exitCode": 0})

    def test_resume_loads_the_selected_session(self):
        resumed = KiroSession("kiro-cli", Path(self.temp.name), resume_id="saved-1")
        resumed.start()
        self.addCleanup(resumed.close)
        self.assertEqual(resumed.session_id, "saved-1")
        self.assertEqual(resumed.transport.calls[-1], ("session/load", {
            "sessionId": "saved-1", "cwd": str(Path(self.temp.name).resolve()), "mcpServers": [],
        }))

    def test_invalid_version_fails_closed(self):
        session = KiroSession("kiro-cli", Path(self.temp.name))
        with patch.object(session.transport, "request", return_value={"protocolVersion": 2}):
            with self.assertRaises(TransportError):
                session.start()
        self.assertTrue(session.transport.closed)

    def test_ambiguous_prompt_failure_forbids_automatic_retry(self):
        with patch.object(self.session.transport, "request", side_effect=TransportError("connection lost")) as request:
            with self.assertRaises(TransportError):
                self.session.prompt("Do work")
            with self.assertRaisesRegex(TransportError, "outcome is unknown"):
                self.session.prompt("Do work")
            self.assertEqual(request.call_count, 1)

    def test_invalid_prompt_result_blocks_retry(self):
        with patch.object(self.session.transport, "request", return_value={}) as request:
            with self.assertRaisesRegex(TransportError, "invalid prompt result"):
                self.session.prompt("Do work")
            with self.assertRaisesRegex(TransportError, "outcome is unknown"):
                self.session.prompt("Do work")
            self.assertEqual(request.call_count, 1)

    def test_permission_during_load_is_scoped_to_resume_id(self):
        resumed = KiroSession("kiro-cli", Path(self.temp.name), resume_id="saved-1")
        original = resumed.transport.request
        request = {"id": 8, "method": "session/request_permission", "params": {
            "sessionId": "saved-1", "options": [{"optionId": "deny"}],
        }}

        def load_with_request(method, params, **kwargs):
            if method == "session/load":
                resumed.transport.events.put(request)
                self.assertEqual(resumed.next_event(timeout=1), request)
            return original(method, params, **kwargs)

        with patch.object(resumed.transport, "request", side_effect=load_with_request):
            resumed.start()
        self.addCleanup(resumed.close)
        self.assertEqual(resumed.session_id, "saved-1")
        self.assertEqual(resumed.transport.replies, [])

    def test_duplicate_permission_ids_are_rejected(self):
        request = {"id": 11, "method": "session/request_permission", "params": {
            "sessionId": "session-1", "options": [{"optionId": "allow"}],
        }}
        self.session.transport.events.put(request)
        self.session.next_event(timeout=1)
        self.session.transport.events.put(request)
        with self.assertRaisesRegex(TransportError, "reused"):
            self.session.next_event(timeout=1)
        self.assertEqual(self.session.transport.replies, [])

    def test_invalid_provider_options_do_not_create_process(self):
        for kwargs in ({"agent": "--trust-all-tools"}, {"model": "--trust-all-tools"},
                       {"resume_id": "\n"}, {"model": "m\nother"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                KiroSession("kiro-cli", Path(self.temp.name), **kwargs)
