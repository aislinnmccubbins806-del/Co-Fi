import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from companion_cli.hub.codex import CodexSession
from companion_cli.hub.transport import TransportError


class CodexAdapterTests(unittest.TestCase):
    def test_packaged_image_is_sent_as_snapshot_not_local_path(self):
        from companion_cli.hub.image_input import ImagePrompt
        with tempfile.TemporaryDirectory() as directory:
            session = CodexSession("codex", Path(directory))
            session.thread_id = "thread-1"
            self.assertTrue(session.supports_image_input())
            for mime in ('image/png', 'image/jpeg'):
                with self.subTest(mime=mime), patch.object(session.transport, "request", return_value={}) as request:
                    session.prompt(ImagePrompt('Review this', {'mimeType': mime, 'data': 'YWJj', 'path': 'unused'}))
                    request.assert_called_once_with('turn/start', {'threadId': 'thread-1', 'input': [
                        {'type': 'text', 'text': 'Review this'},
                        {'type': 'image', 'url': 'data:' + mime + ';base64,YWJj'},
                    ]})

    def test_expired_request_id_can_be_reused_after_cleanup(self):
        with tempfile.TemporaryDirectory() as directory:
            session = CodexSession("codex", Path(directory))
            session.thread_id = "thread-1"
            approval = {"id": 15, "method": "item/commandExecution/requestApproval", "params": {"threadId": "thread-1"}}
            session.transport.events.put(approval)
            session.next_event(timeout=1)
            session.clear_pending_requests()
            with self.assertRaises(ValueError):
                session.respond(15, "accept")
            session.transport.events.put(approval)
            self.assertEqual(session.next_event(timeout=1), approval)

    def test_model_list_comes_from_provider_and_reports_more_pages(self):
        with tempfile.TemporaryDirectory() as directory:
            session = CodexSession("codex", Path(directory))
            session.thread_id = "thread-1"
            pages = [{"data": [{"model": "example", "displayName": "Example"}], "nextCursor": "more"},
                     {"data": [{"model": "second"}], "nextCursor": None}]
            with patch.object(session.transport, "request", side_effect=pages) as request:
                self.assertEqual(session.list_models(), {"models": [{"id": "example", "name": "Example"}, {"id": "second", "name": "second"}], "has_more": False})
                self.assertEqual(request.call_args_list[1].args, ("model/list", {"limit": 100, "includeHidden": False, "cursor": "more"}))
            with patch.object(session.transport, "request", return_value={"data": [], "nextCursor": "same"}):
                with self.assertRaisesRegex(TransportError, "repeated"):
                    session.list_models()
            with patch.object(session.transport, "request", return_value={"data": [None]}):
                with self.assertRaises(TransportError):
                    session.list_models()
    def test_model_change_is_applied_to_next_turn_only_when_sent(self):
        with tempfile.TemporaryDirectory() as directory:
            session = CodexSession("codex", Path(directory))
            session.thread_id = "thread-1"
            with patch.object(session.transport, "request", return_value={}) as request:
                session.set_model("model-example")
                request.assert_not_called()
                session.prompt("Hello")
                self.assertEqual(request.call_args.args[1]["model"], "model-example")
                with self.assertRaises(ValueError):
                    session.set_model("\n")
    def test_resume_exposes_provider_history_without_sending_a_prompt(self):
        with tempfile.TemporaryDirectory() as directory:
            session = CodexSession("codex", Path(directory), resume_id="thread-1")
            thread = {"id": "thread-1", "turns": [{"items": [
                {"type": "userMessage", "content": [{"type": "text", "text": "Earlier request"}]},
                {"type": "agentMessage", "text": "Earlier response"},
            ]}]}
            with patch.object(session.transport, "start"), patch.object(session.transport, "notify"), patch.object(session.transport, "request", side_effect=[{}, {"thread": thread}]) as request:
                self.assertEqual(session.start(), "thread-1")
                history = session.next_event(timeout=1)
                self.assertEqual(history["params"]["messages"], [
                    {"role": "user", "text": "Earlier request"},
                    {"role": "agent", "text": "Earlier response"},
                ])
                self.assertEqual([call.args[0] for call in request.call_args_list], ["initialize", "thread/resume"])

    def test_resume_rejects_a_different_returned_thread(self):
        with tempfile.TemporaryDirectory() as directory:
            session = CodexSession("codex", Path(directory), resume_id="selected")
            with patch.object(session.transport, "start"), patch.object(session.transport, "notify"), patch.object(session.transport, "request", side_effect=[{}, {"thread": {"id": "different"}}]), patch.object(session.transport, "close") as close:
                with self.assertRaises(TransportError):
                    session.start()
                close.assert_called_once()
                self.assertIsNone(session.thread_id)
    def test_initialization_and_prompts_use_returned_thread(self):
        with tempfile.TemporaryDirectory() as directory:
            session = CodexSession("codex", Path(directory))
            with patch.object(session.transport, "start"), patch.object(session.transport, "notify") as notify, patch.object(session.transport, "request", side_effect=[{}, {"thread": {"id": "thread-1"}}, {"turn": {"id": "turn-1"}}]) as request:
                self.assertEqual(session.start(), "thread-1")
                session.prompt("Hello")
                self.assertEqual(request.call_args.args, ("turn/start", {"threadId": "thread-1", "input": [{"type": "text", "text": "Hello"}]}))
                notify.assert_called_once_with("initialized", {})

    def test_missing_thread_is_an_error_and_closes_process(self):
        with tempfile.TemporaryDirectory() as directory:
            session = CodexSession("codex", Path(directory))
            with patch.object(session.transport, "start"), patch.object(session.transport, "notify"), patch.object(session.transport, "request", side_effect=[{}, {}]), patch.object(session.transport, "close") as close:
                with self.assertRaises(TransportError):
                    session.start()
                close.assert_called_once()

    def test_approval_must_be_observed_and_offered(self):
        with tempfile.TemporaryDirectory() as directory:
            session = CodexSession("codex", Path(directory))
            session.thread_id = "thread-1"
            session.transport.events.put({"id": 12, "method": "item/commandExecution/requestApproval", "params": {"threadId": "thread-1", "availableDecisions": ["decline", "cancel"]}})
            session.next_event(timeout=1)
            with self.assertRaises(ValueError):
                session.respond(12, "accept")
            with patch.object(session.transport, "reply") as reply:
                session.respond(12, "decline")
                reply.assert_called_once_with(12, result={"decision": "decline"})
            with self.assertRaises(ValueError):
                session.respond(12, "decline")

    def test_unsupported_requests_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            session = CodexSession("codex", Path(directory))
            session.transport.events.put({"id": 13, "method": "unknown/request", "params": {}})
            with patch.object(session.transport, "reply") as reply:
                event = session.next_event(timeout=1)
                self.assertEqual(event["method"], "cofai/unsupported_request")
                self.assertEqual(reply.call_args.kwargs["error"]["code"], -32601)

    def test_resolved_request_cannot_be_answered_and_duplicate_id_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            session = CodexSession("codex", Path(directory))
            session.thread_id = "thread-1"
            approval = {"id": 15, "method": "item/commandExecution/requestApproval", "params": {"threadId": "thread-1"}}
            session.transport.events.put(approval)
            session.next_event(timeout=1)
            session.transport.events.put(approval)
            with self.assertRaisesRegex(TransportError, "reused"):
                session.next_event(timeout=1)
            session.transport.events.put({"method": "serverRequest/resolved", "params": {"threadId": "thread-1", "requestId": 15}})
            session.next_event(timeout=1)
            with self.assertRaises(ValueError):
                session.respond(15, "accept")

    def test_late_resolution_for_reused_id_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            session = CodexSession("codex", Path(directory))
            session.thread_id = "thread-1"
            first = {"id": 15, "method": "item/commandExecution/requestApproval", "params": {"threadId": "thread-1"}}
            second = {"id": 15, "method": "item/fileChange/requestApproval", "params": {"threadId": "thread-1"}}
            session.transport.events.put(first)
            session.next_event(timeout=1)
            with patch.object(session.transport, "reply"):
                session.respond(15, "decline")
            session.transport.events.put(second)
            session.next_event(timeout=1)
            session.transport.events.put({"method": "serverRequest/resolved", "params": {"threadId": "thread-1", "requestId": 15}})
            with self.assertRaisesRegex(TransportError, "ambiguous"):
                session.next_event(timeout=1)

    def test_resolved_retirement_allows_unambiguous_id_reuse(self):
        with tempfile.TemporaryDirectory() as directory:
            session = CodexSession("codex", Path(directory))
            session.thread_id = "thread-1"
            approval = {"id": 15, "method": "item/commandExecution/requestApproval", "params": {"threadId": "thread-1"}}
            resolution = {"method": "serverRequest/resolved", "params": {"threadId": "thread-1", "requestId": 15}}
            session.transport.events.put(approval)
            session.next_event(timeout=1)
            with patch.object(session.transport, "reply"):
                session.respond(15, "decline")
            session.transport.events.put(resolution)
            self.assertEqual(session.next_event(timeout=1)["method"], "cofai/retired_request_resolved")
            session.transport.events.put(approval)
            session.next_event(timeout=1)
            session.transport.events.put(resolution)
            self.assertEqual(session.next_event(timeout=1), resolution)
            with self.assertRaises(ValueError):
                session.respond(15, "accept")

    def test_multiple_retired_generations_need_matching_resolution_count(self):
        with tempfile.TemporaryDirectory() as directory:
            session = CodexSession("codex", Path(directory))
            session.thread_id = "thread-1"
            request = {"id": 15, "method": "item/commandExecution/requestApproval", "params": {"threadId": "thread-1"}}
            resolution = {"method": "serverRequest/resolved", "params": {"threadId": "thread-1", "requestId": 15}}
            with patch.object(session.transport, 'reply'):
                for _ in range(2):
                    session.transport.events.put(request)
                    session.next_event(timeout=1)
                    session.respond(15, 'decline')
                session.transport.events.put(resolution)
                self.assertEqual(session.next_event(timeout=1)['method'], 'cofai/retired_request_resolved')
                session.transport.events.put(request)
                session.next_event(timeout=1)
                session.transport.events.put(resolution)
                with self.assertRaisesRegex(TransportError, 'ambiguous'):
                    session.next_event(timeout=1)

    def test_unsupported_request_cannot_reply_to_an_outstanding_approval_id(self):
        with tempfile.TemporaryDirectory() as directory:
            session = CodexSession("codex", Path(directory))
            session.thread_id = "thread-1"
            session.transport.events.put({"id": 15, "method": "item/commandExecution/requestApproval", "params": {"threadId": "thread-1"}})
            session.next_event(timeout=1)
            session.transport.events.put({"id": 15, "method": "unsupported/request", "params": {}})
            with patch.object(session.transport, "reply") as reply, self.assertRaisesRegex(TransportError, "reused"):
                session.next_event(timeout=1)
            reply.assert_not_called()

    def test_rejected_unsupported_request_cannot_resolve_a_reused_approval(self):
        with tempfile.TemporaryDirectory() as directory:
            session = CodexSession("codex", Path(directory))
            session.thread_id = "thread-1"
            session.transport.events.put({"id": 15, "method": "unsupported/request", "params": {}})
            with patch.object(session.transport, 'reply'):
                session.next_event(timeout=1)
            session.transport.events.put({"id": 15, "method": "item/commandExecution/requestApproval", "params": {"threadId": "thread-1"}})
            session.next_event(timeout=1)
            session.transport.events.put({"method": "serverRequest/resolved", "params": {"threadId": "thread-1", "requestId": 15}})
            with self.assertRaisesRegex(TransportError, "ambiguous"):
                session.next_event(timeout=1)

    def test_manager_stops_session_on_ambiguous_reused_resolution(self):
        from companion_cli.hub.manager import SessionManager
        with tempfile.TemporaryDirectory() as directory:
            adapter = CodexSession("codex", Path(directory))
            adapter.thread_id = "thread-1"
            manager = SessionManager()
            with patch.object(adapter, 'start', return_value='thread-1'), \
                 patch.object(adapter, 'close'), patch.object(adapter.transport, 'reply') as reply:
                live = manager.add('one', lambda: adapter, provider='codex')
                def wait_for(predicate):
                    deadline = time.monotonic() + 5
                    while time.monotonic() < deadline:
                        if predicate(): return
                        time.sleep(.01)
                    self.fail(f'Timed out; state={live.status}, approvals={live.approvals}')
                try:
                    wait_for(lambda: live.status == 'ready')
                    first = {'id': 15, 'method': 'item/commandExecution/requestApproval', 'params': {'threadId': 'thread-1'}}
                    second = {'id': 15, 'method': 'item/fileChange/requestApproval', 'params': {'threadId': 'thread-1'}}
                    adapter.transport.events.put(first)
                    wait_for(lambda: live.approvals.get(15) is first)
                    manager.respond_permission('one', 15, 'decline', expected_request=first)
                    adapter.transport.events.put(second)
                    wait_for(lambda: live.approvals.get(15) is second)
                    adapter.transport.events.put({'method': 'serverRequest/resolved', 'params': {'threadId': 'thread-1', 'requestId': 15}})
                    wait_for(lambda: live.status == 'error')
                    self.assertFalse(live.approvals)
                    self.assertEqual(reply.call_count, 1)
                    with self.assertRaises(ValueError):
                        manager.respond_permission('one', 15, 'accept', expected_request=second)
                finally:
                    manager.close()

    def test_retirement_tracking_capacity_fails_closed_without_blocking_cleanup(self):
        with tempfile.TemporaryDirectory() as directory:
            session = CodexSession("codex", Path(directory))
            session.thread_id = "thread-1"
            session._unresolved_retired = {index.to_bytes(32, 'big'): 1 for index in range(16_384)}
            request = {"id": 99, "method": "item/commandExecution/requestApproval", "params": {"threadId": "thread-1"}}
            session.transport.events.put(request)
            session.next_event(timeout=1)
            session.clear_pending_requests()
            self.assertTrue(session._retired_overflow)
            session.transport.events.put(request)
            session.next_event(timeout=1)
            session.transport.events.put({"method": "serverRequest/resolved", "params": {"threadId": "thread-1", "requestId": 99}})
            with self.assertRaisesRegex(TransportError, "ambiguous"):
                session.next_event(timeout=1)
            session.clear_pending_requests()

    def test_input_requires_explicit_answers_and_rejects_secret_requests(self):
        with tempfile.TemporaryDirectory() as directory:
            session = CodexSession("codex", Path(directory))
            session.thread_id = "thread-1"
            session.transport.events.put({"id": 20, "method": "item/tool/requestUserInput", "params": {"threadId": "thread-1", "questions": [{"id": "choice", "question": "Which?"}]}})
            self.assertEqual(session.next_event(timeout=1)["id"], 20)
            with self.assertRaises(ValueError):
                session.respond_input(20, {})
            with patch.object(session.transport, "reply") as reply:
                session.respond_input(20, {"choice": "First"})
                reply.assert_called_once_with(20, result={"answers": {"choice": {"answers": ["First"]}}})
            session.transport.events.put({"id": 21, "method": "item/tool/requestUserInput", "params": {"threadId": "thread-1", "questions": [{"id": "password", "isSecret": True}]}})
            with patch.object(session.transport, "reply") as reply:
                self.assertEqual(session.next_event(timeout=1)["method"], "cofai/unsupported_request")
                self.assertEqual(reply.call_args.kwargs["error"]["code"], -32601)
