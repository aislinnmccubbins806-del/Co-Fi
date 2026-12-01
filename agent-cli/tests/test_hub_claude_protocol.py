"""Claude event checks based on observed stream fields."""
import unittest

from companion_cli.hub.claude_protocol import classify_result, validate_session_init
from companion_cli.hub.transport import TransportError


class ClaudeProtocolTests(unittest.TestCase):
    def test_result_error_flag_takes_precedence_over_success_subtype(self):
        result = {"type": "result", "subtype": "success", "is_error": True,
                  "terminal_reason": "api_error", "session_id": "selected"}
        self.assertEqual(classify_result(result, "selected"), "error")
        self.assertEqual(classify_result({**result, "is_error": False}, "selected"), "error")
        self.assertEqual(classify_result({**result, "is_error": False, "terminal_reason": None}, "selected"), "completed")
        self.assertEqual(classify_result({**result, "is_error": False, "terminal_reason": None, "subtype": "other"}, "selected"), "stopped")
        for invalid in ({**result, "is_error": None}, {**result, "session_id": "other"}, {**result, "subtype": None}):
            with self.subTest(invalid=invalid), self.assertRaises(TransportError):
                classify_result(invalid, "selected")

    def test_initialization_must_confirm_selected_session(self):
        event = {"type": "system", "subtype": "init", "session_id": "selected"}
        validate_session_init(event, "selected")
        with self.assertRaises(TransportError):
            validate_session_init(event, "different")

    def test_requested_interrupt_with_provider_abort_is_stopped(self):
        result = {"type": "result", "subtype": "error_during_execution", "is_error": True,
                  "terminal_reason": "aborted_streaming", "session_id": "selected"}
        self.assertEqual(classify_result(result, "selected", interrupt_requested=True), "stopped")
        self.assertEqual(classify_result(result, "selected"), "error")
        self.assertEqual(classify_result({**result, "terminal_reason": "api_error"}, "selected", interrupt_requested=True), "error")
