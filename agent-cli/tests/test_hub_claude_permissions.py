import unittest
import sys
import tempfile
from pathlib import Path
from unittest.mock import Mock

from companion_cli.hub.claude_permissions import ClaudePermissionGate
from companion_cli.hub.claude_transport import ClaudeStreamProcess
from companion_cli.hub.transport import TransportError


def request(request_id="r1", **fields):
    body = {"subtype": "can_use_tool", "tool_name": "Read", "tool_use_id": "tool-1", "input": {"path": "file.txt"}}
    body.update(fields)
    return {"type": "control_request", "request_id": request_id, "request": body}


class ClaudePermissionTests(unittest.TestCase):
    def setUp(self):
        self.transport = Mock()
        self.gate = ClaudePermissionGate(self.transport)

    def test_explicit_allow_sends_original_input_without_persistent_permissions(self):
        event = request()
        self.gate.observe(event)
        self.transport._send.assert_not_called()
        event["request"]["input"]["path"] = "changed.txt"
        self.gate.respond("r1", "allow")
        self.transport._send.assert_called_once_with({"type": "control_response", "response": {
            "subtype": "success", "request_id": "r1", "response": {"behavior": "allow", "updatedInput": {"path": "file.txt"}},
        }})
        with self.assertRaises(ValueError):
            self.gate.respond("r1", "allow")

    def test_explicit_deny_and_withdrawal_do_not_approve(self):
        self.gate.observe(request())
        self.gate.respond("r1", "deny")
        response = self.transport._send.call_args.args[0]["response"]["response"]
        self.assertEqual(response["behavior"], "deny")
        self.assertNotIn("updatedPermissions", response)
        self.gate.observe(request("r2"))
        self.assertTrue(self.gate.cancel("r2"))
        self.assertFalse(self.gate.cancel("r2"))
        with self.assertRaises(ValueError):
            self.gate.respond("r2", "allow")
        self.assertEqual(self.transport._send.call_count, 1)

    def test_late_cancellation_for_reused_id_is_ambiguous(self):
        self.gate.observe(request('same'))
        self.gate.respond('same', 'deny')
        self.gate.observe(request('same', tool_use_id='new-tool'))
        with self.assertRaisesRegex(TransportError, 'ambiguous'):
            self.gate.cancel('same')
        self.assertEqual(self.transport._send.call_count, 1)

    def test_observed_old_cancellation_allows_safe_reuse(self):
        self.gate.observe(request('same'))
        self.gate.respond('same', 'deny')
        self.assertFalse(self.gate.cancel('same'))
        self.gate.observe(request('same', tool_use_id='new-tool'))
        self.assertTrue(self.gate.cancel('same'))
        self.transport._send.assert_called_once()

    def test_multiple_retirements_and_capacity_do_not_guess(self):
        for tool in ('one', 'two'):
            self.gate.observe(request('same', tool_use_id=tool))
            self.gate.respond('same', 'deny')
        self.assertFalse(self.gate.cancel('same'))
        self.gate.observe(request('same', tool_use_id='three'))
        with self.assertRaisesRegex(TransportError, 'ambiguous'):
            self.gate.cancel('same')
        self.gate.clear()
        self.gate._retired = {index.to_bytes(32, 'big'): 1 for index in range(16_384)}
        self.gate.observe(request('new'))
        self.gate.clear()
        self.assertTrue(self.gate._retired_overflow)
        self.gate.observe(request('new'))
        with self.assertRaisesRegex(TransportError, 'ambiguous'):
            self.gate.cancel('new')
        self.gate.clear()

    def test_unsupported_and_duplicate_requests_fail_closed(self):
        for event in (request(requires_user_interaction=True), request(requires_user_interaction="false"),
                      request(tool_use_id=""), request(input=[]), {"type": "control_request", "request": {}}):
            with self.subTest(event=event), self.assertRaises(ValueError):
                self.gate.observe(event)
        self.gate.observe(request())
        with self.assertRaises(TransportError):
            self.gate.observe(request())
        with self.assertRaises(ValueError):
            self.gate.respond("r1", "always")
        self.transport._send.assert_not_called()

    def test_failed_send_cannot_be_retried_ambiguously(self):
        self.gate.observe(request())
        self.transport._send.side_effect = TransportError("closed")
        with self.assertRaises(TransportError):
            self.gate.respond("r1", "deny")
        self.transport._send.side_effect = None
        with self.assertRaises(ValueError):
            self.gate.respond("r1", "deny")
        self.assertEqual(self.transport._send.call_count, 1)

    def test_permission_roundtrip_over_real_stdio_fixture(self):
        fixture = r'''
import json, sys
message=json.loads(sys.stdin.readline())
print(json.dumps({"type":"control_response","response":{"subtype":"success","request_id":message["request_id"],"response":{}}}),flush=True)
print(json.dumps({"type":"control_request","request_id":"r1","request":{"subtype":"can_use_tool","tool_name":"Read","tool_use_id":"tool-1","input":{"path":"file.txt"}}}),flush=True)
reply=json.loads(sys.stdin.readline())
print(json.dumps({"type":"fixture_ack","received":reply}),flush=True)
'''
        with tempfile.TemporaryDirectory() as directory:
            transport = ClaudeStreamProcess([sys.executable, "-u", "-c", fixture], Path(directory))
            transport.start()
            try:
                transport.control({"subtype": "initialize"}, timeout=5)
                gate = ClaudePermissionGate(transport)
                gate.observe(transport.events.get(timeout=5))
                gate.respond("r1", "deny")
                event = transport.events.get(timeout=5)
                self.assertEqual(event["type"], "fixture_ack")
                self.assertEqual(event["received"]["response"]["response"]["behavior"], "deny")
            finally:
                transport.close()
