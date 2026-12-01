"""Role setup and explicit role delivery through the hub."""
import os
import sys
import tempfile
import time
import unittest
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from companion_cli.hub.manager import Session
from companion_cli.hub.terminal import Hub


class RoleBackend:
    def __init__(self, executable, workspace):
        self.roles = {}
    def start(self):
        return {"role_versions": [1]}
    def open_session(self, name):
        return {"mode": "ask"}
    def permissions(self, name):
        return {"mode": "ask"}
    def list_roles(self):
        return {"roles": [{"name": r["name"], "title": r["title"]} for r in self.roles.values()]}
    def get_role(self, name):
        return {"role": dict(self.roles[name])}
    def create_role(self, role):
        self.roles[role["name"]] = dict(role)
        return {"role": dict(role)}
    def set_role_field(self, name, field, value):
        self.roles[name][field] = value
        return {"role": dict(self.roles[name])}
    def remove_role(self, name):
        del self.roles[name]
    def close(self):
        pass


class HubRoleTests(unittest.TestCase):
    def test_applied_role_is_not_retryable_after_local_bookkeeping_failure(self):
        for failure_point in ('_log_message', '_record_task'):
            with self.subTest(failure_point=failure_point), tempfile.TemporaryDirectory() as directory:
                hub = Hub(Path(directory))
                session = Session('engineer', SimpleNamespace(close=lambda: None), 'kiro', status='ready')
                hub.manager.sessions['engineer'] = session
                hub.lines['engineer'] = deque()
                hub._role_draft = ('engineer', session, 'builder', 'Role: Builder', 'ask')
                try:
                    with patch.object(hub.manager, 'send') as send, \
                         patch.object(hub, failure_point, side_effect=OSError('local update failed')):
                        self.assertTrue(hub.submit('/role apply'), hub.notice)
                        self.assertIsNone(hub._role_draft)
                        self.assertEqual(hub._role_assignments['engineer'], (session, 'builder', 'ask'))
                        self.assertIn('local', hub.notice)
                        self.assertFalse(hub.submit('/role apply'))
                        send.assert_called_once_with('engineer', 'Role: Builder')
                finally:
                    hub.close()

    def test_role_rejected_before_send_keeps_reviewed_draft(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            session = Session('engineer', SimpleNamespace(close=lambda: None), 'kiro', status='ready')
            hub.manager.sessions['engineer'] = session
            hub.lines['engineer'] = deque()
            draft = ('engineer', session, 'builder', 'Role: Builder', 'ask')
            hub._role_draft = draft
            try:
                with patch.object(hub.manager, 'send', side_effect=RuntimeError('Session is not ready')):
                    self.assertFalse(hub.submit('/role apply'))
                    self.assertIs(hub._role_draft, draft)
                    self.assertNotIn('engineer', hub._role_assignments)
            finally:
                hub.close()

    @unittest.skipUnless(os.environ.get('COFAI_RUST_BACKEND_TEST'), 'Rust backend not configured')
    def test_missing_caffie_role_explains_preview_and_creation(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), command_backend_executable=Path(os.environ['COFAI_RUST_BACKEND_TEST']))
            def wait():
                deadline = time.monotonic() + 10
                while hub._role_pending is not None and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(.01)
                hub.poll()
                self.assertIsNone(hub._role_pending)
            try:
                self.assertTrue(hub.submit('/role template caffie'))
                self.assertTrue(hub.submit('/role show caffie'))
                wait()
                output = '\n'.join(hub.system_lines)
                self.assertIn('A template preview does not create a role', output)
                self.assertIn('/role create caffie caffie', output)
                self.assertEqual(hub.names(), [])
                self.assertTrue(hub.submit('/role create caffie caffie'))
                wait()
                self.assertTrue(hub.submit('/role show caffie'))
                wait()
                self.assertIn('Caffie - team guide', hub.system_lines[-1])
            finally:
                hub.close()

    def test_role_submission_does_not_claim_provider_acceptance(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory))
            session = Session('reviewer', SimpleNamespace(close=lambda: None), 'kiro', status='ready')
            hub.manager.sessions['reviewer'] = session
            hub.lines['reviewer'] = deque()
            hub._role_draft = ('reviewer', session, 'editor', 'Role: Editor', 'ask')
            try:
                with patch.object(hub.manager, 'send') as send:
                    self.assertTrue(hub.submit('/role apply'), hub.notice)
                    send.assert_called_once_with('reviewer', 'Role: Editor')
                    self.assertIn('provider acceptance not yet confirmed', str(hub.lines['reviewer']))
                    self.assertIn('submitted', hub.notice)
                    session.events.put({'type': 'error', 'message': 'provider rejected request'})
                    hub.poll()
                    self.assertIn('provider rejected request', str(hub.lines['reviewer']))
                    with patch.object(hub, '_command_settings'):
                        self.assertTrue(hub.submit('/role status'))
                    self.assertIn('Last submitted role', str(hub.lines['reviewer']))
                    self.assertIn('provider acceptance not confirmed', str(hub.lines['reviewer']))
            finally:
                hub.close()

    def test_wrong_role_from_backend_never_starts_or_stages_a_session(self):
        class MismatchedRoleBackend(RoleBackend):
            def get_role(self, name):
                return {"role": {"version": 1, "name": "other", "title": "Other", "mission": "Unrelated",
                                 "behavior": "", "boundaries": "", "instructions": "", "recommended_mode": "ask"}}
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), command_backend_executable=Path(sys.executable))
            def wait():
                deadline = time.monotonic() + 5
                while hub._role_pending is not None and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(.01)
                hub.poll()
                self.assertIsNone(hub._role_pending)
            try:
                with patch("companion_cli.hub.terminal.RustCommandBackend", MismatchedRoleBackend), \
                     patch.object(hub, "add") as add, patch.object(hub.manager, "send") as send:
                    self.assertTrue(hub.submit("/agent new kiro helper --role intended"))
                    wait()
                    self.assertIn("Invalid backend response", str(hub.system_lines))
                    add.assert_not_called()
                    session = Session("first", SimpleNamespace(close=lambda: None), "kiro", status="ready")
                    hub.manager.sessions["first"] = session
                    hub.lines["first"] = deque()
                    self.assertTrue(hub.submit("/role prepare intended"))
                    wait()
                    self.assertIn("Invalid backend response", str(hub.lines["first"]))
                    self.assertIsNone(hub._role_draft)
                    send.assert_not_called()
            finally:
                hub.close()

    def test_missing_role_does_not_start_or_resume_provider(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), command_backend_executable=Path(sys.executable))
            def wait():
                deadline = time.monotonic() + 5
                while hub._role_pending is not None and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(.01)
                hub.poll()
                self.assertIsNone(hub._role_pending)
            try:
                saved = SimpleNamespace(name="saved", provider="kiro", session_id="saved-id")
                with patch("companion_cli.hub.terminal.RustCommandBackend", RoleBackend), \
                     patch.object(hub, "add") as add, patch.object(hub.store, "list", return_value=[saved]), \
                     patch.object(hub.manager, "send") as send:
                    self.assertTrue(hub.submit("/agent new kiro helper --role missing"))
                    wait()
                    self.assertIn("Role error", str(hub.system_lines))
                    self.assertTrue(hub.submit("/resume saved --role missing"))
                    wait()
                    self.assertIn("Role error", str(hub.system_lines))
                    add.assert_not_called()
                    send.assert_not_called()
                    self.assertEqual(hub.names(), [])
            finally:
                hub.close()

    def test_staged_role_is_not_replaced_or_start_another_agent(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), command_backend_executable=Path(sys.executable))
            session = Session("first", SimpleNamespace(close=lambda: None), "kiro", status="ready")
            hub.manager.sessions["first"] = session
            hub.lines["first"] = deque()
            def wait():
                deadline = time.monotonic() + 5
                while hub._role_pending is not None and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(.01)
                hub.poll()
                self.assertIsNone(hub._role_pending)
            try:
                with patch("companion_cli.hub.terminal.RustCommandBackend", RoleBackend), \
                     patch.object(hub, "add") as add, patch.object(hub.manager, "send") as send:
                    self.assertTrue(hub.submit("/role create first-role engineer"))
                    wait()
                    self.assertTrue(hub.submit("/role prepare first-role"))
                    wait()
                    draft = hub._role_draft
                    self.assertIsNotNone(draft)
                    self.assertTrue(hub.submit("/clear"))
                    self.assertTrue(hub.submit("/role review"))
                    self.assertIn("Role: Engineer", str(hub.lines["first"]))
                    self.assertIs(hub._role_draft, draft)
                    self.assertFalse(hub.submit("/role prepare missing"))
                    self.assertIn("already staged", hub.notice)
                    self.assertIs(hub._role_draft, draft)
                    self.assertFalse(hub.submit("/agent new kiro second --role missing"))
                    self.assertFalse(hub.submit("/resume second --role missing"))
                    self.assertIs(hub._role_draft, draft)
                    add.assert_not_called()
                    send.assert_not_called()
                    self.assertTrue(hub.submit("/role discard"))
                    self.assertIsNone(hub._role_draft)
                    self.assertFalse(hub.submit("/role discard"))
            finally:
                hub.close()

    def test_template_preview_is_read_only_and_explains_recommendation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hub = Hub(root)
            try:
                with patch.object(hub.manager, "send") as send:
                    with patch.object(hub.manager, 'add') as add, \
                         patch('companion_cli.hub.caffie_preferences.load', return_value=None):
                        self.assertTrue(hub.submit('/caffie'))
                        self.assertIn('Template selected: caffie', '\n'.join(hub.system_lines))
                        self.assertTrue(hub.submit('/role template caffie'))
                        self.assertIn('Caffie', hub.system_lines[-1])
                        self.assertIn('permissions do not change', hub.system_lines[-1])
                        add.assert_not_called()
                    self.assertTrue(hub.submit("/role templates"))
                    self.assertIn("tester:", hub.system_lines[-1])
                    self.assertIn("architect:", hub.system_lines[-1])
                    self.assertTrue(hub.submit("/role template TeStEr"))
                    preview = hub.system_lines[-1]
                    for field in ("title:", "mission:", "behavior:", "boundaries:", "instructions:", "recommended_mode:"):
                        self.assertIn(field, preview)
                    self.assertIn("permissions do not change", preview)
                    self.assertFalse(hub.submit("/role template nonexistent"))
                    self.assertIn("Unknown or invalid", hub.notice)
                    send.assert_not_called()
                    self.assertFalse((root / ".cofai").exists())
            finally:
                hub.close()

    def test_new_agent_role_is_staged_without_sending(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), command_backend_executable=Path(sys.executable))
            def wait():
                deadline = time.monotonic() + 5
                while hub._role_pending is not None and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(0.01)
                hub.poll()
                self.assertIsNone(hub._role_pending)
            def add(provider, name, **kwargs):
                session = Session(name, SimpleNamespace(close=lambda: None), "kiro", status="ready")
                hub.manager.sessions[name] = session
                hub.lines[name] = deque()
                hub.responses[name] = ""
                hub.current_response[name] = ""
                hub.selected = 0
            try:
                with patch("companion_cli.hub.terminal.RustCommandBackend", RoleBackend), \
                     patch.object(hub, "add", side_effect=add), patch.object(hub.manager, "send") as send:
                    self.assertTrue(hub.submit("/role create scout explorer"), hub.notice)
                    wait()
                    self.assertTrue(hub.submit("/New Agent kiro helper --role scout"), hub.notice)
                    wait()
                    self.assertIn("Role: Explorer", str(hub.lines["helper"]))
                    send.assert_not_called()
                    self.assertTrue(hub.submit("/role apply"), hub.notice)
                    self.assertEqual(send.call_args.args[0], "helper")
            finally:
                hub.close()

    def test_create_edit_and_review_before_explicit_session_delivery(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), command_backend_executable=Path(sys.executable))
            first = Session("engineer", SimpleNamespace(close=lambda: None), "kiro", status="ready")
            second = Session("reviewer", SimpleNamespace(close=lambda: None), "kiro", status="ready")
            for session in (first, second):
                hub.manager.sessions[session.name] = session
                hub.lines[session.name] = deque()
                hub.responses[session.name] = ""
                hub.current_response[session.name] = ""
            def wait():
                deadline = time.monotonic() + 5
                while hub._role_pending is not None and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(0.01)
                hub.poll()
                self.assertIsNone(hub._role_pending)
            try:
                with patch("companion_cli.hub.terminal.RustCommandBackend", RoleBackend), patch.object(hub.manager, "send") as send:
                    self.assertTrue(hub.submit("/role create craft engineer"), hub.notice)
                    wait()
                    self.assertTrue(hub.submit('/role set craft behavior "Use careful tests"'), hub.notice)
                    wait()
                    self.assertTrue(hub.submit("/role prepare craft"), hub.notice)
                    wait()
                    send.assert_not_called()
                    self.assertIn("Use careful tests", str(hub.lines["engineer"]))
                    self.assertIn("Role recommends Cof-Ai command mode: ask; session mode when checked: ask", str(hub.lines["engineer"]))
                    hub.selected = 1
                    self.assertFalse(hub.submit("/role review"))
                    self.assertFalse(hub.submit("/role apply"))
                    draft = hub._role_draft
                    self.assertFalse(hub.submit("/role discard"))
                    self.assertIs(hub._role_draft, draft)
                    send.assert_not_called()
                    hub.selected = 0
                    self.assertTrue(hub.submit("/role apply"), hub.notice)
                    sent_name, sent_text = send.call_args.args
                    self.assertEqual(sent_name, "engineer")
                    self.assertIn("Behavior: Use careful tests", sent_text)
                    self.assertIn(sent_text, list(hub.lines["engineer"]))
                    self.assertNotIn(sent_text, str(hub.lines["reviewer"]))
                    self.assertIn("permissions unchanged", hub.notice)
                    self.assertTrue(hub.submit("/role status"), hub.notice)
                    deadline = time.monotonic() + 5
                    while "engineer" in hub._command_pending and time.monotonic() < deadline:
                        hub.poll()
                        time.sleep(0.01)
                    self.assertNotIn("engineer", hub._command_pending)
                    self.assertIn("recommended Cof-Ai command mode: ask", str(hub.lines["engineer"]))
                    self.assertFalse(hub.submit("/role apply"))
                    self.assertTrue(hub.submit("/role remove craft"), hub.notice)
                    wait()
                    self.assertTrue(hub.submit("/role list"), hub.notice)
                    wait()
                    self.assertIn("(none)", str(hub.lines["engineer"]))
            finally:
                hub.close()

    @unittest.skipUnless(os.name == "nt" and os.environ.get("COFAI_RUST_BACKEND_TEST"),
                         "Windows Rust backend executable not configured")
    def test_workspace_roles_persist_and_remain_independent_of_agent_permissions(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            executable = Path(os.environ["COFAI_RUST_BACKEND_TEST"])
            def wait(hub):
                deadline = time.monotonic() + 10
                while hub._role_pending is not None and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(0.01)
                hub.poll()
                self.assertIsNone(hub._role_pending)
                self.assertFalse(hub.notice.startswith("Role error"), str(hub.system_lines))
            first = Hub(root, command_backend_executable=executable)
            try:
                for template in ("tester", "architect"):
                    self.assertTrue(first.submit(f"/role create {template}-sample {template}"), first.notice)
                    wait(first)
                    self.assertIn(template.title(), str(first.system_lines))
                self.assertTrue(first.submit("/role create artisan engineer"), first.notice)
                wait(first)
                self.assertTrue(first.submit('/role set artisan boundaries "Stay in the assigned folder"'), first.notice)
                wait(first)
            finally:
                first.close()
            second = Hub(root, command_backend_executable=executable)
            try:
                self.assertTrue(second.submit("/role list"), second.notice)
                wait(second)
                self.assertIn("artisan", str(second.system_lines))
                self.assertTrue(second.submit("/role show artisan"), second.notice)
                wait(second)
                self.assertIn("Stay in the assigned folder", str(second.system_lines))
                self.assertEqual(second.names(), [])
                self.assertTrue(second.submit("/role set artisan recommended_mode automatic"), second.notice)
                wait(second)
                session = Session("agent", SimpleNamespace(close=lambda: None), "kiro", status="ready")
                second.manager.sessions["agent"] = session
                second.lines["agent"] = deque()
                second.responses["agent"] = ""
                second.current_response["agent"] = ""
                self.assertTrue(second.submit("/role prepare artisan"), second.notice)
                wait(second)
                self.assertIn("Role recommends Cof-Ai command mode: automatic; session mode when checked: ask", str(second.lines["agent"]))
                with patch.object(second.manager, "send"):
                    self.assertTrue(second.submit("/role apply"), second.notice)
                backend = second._get_command_backend("agent", session)
                self.assertEqual(backend.permissions("agent")["mode"], "ask")
                self.assertTrue(second.submit("/role remove artisan"), second.notice)
                wait(second)
            finally:
                second.close()
