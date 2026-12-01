import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from companion_cli.hub import verification_handoff as handoff
from companion_cli.hub.terminal import Hub


class VerificationHandoffTests(unittest.TestCase):
    def test_installed_start_tracks_hosts_by_workspace(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            a, b = root / 'A', root / 'B'
            a.mkdir()
            b.mkdir()
            executable = root / 'host.exe'
            executable.touch()
            first = Mock(pid=101, poll=Mock(return_value=None))
            second = Mock(pid=102, poll=Mock(return_value=None))
            hub = SimpleNamespace(workspace=a, _show_list=Mock())
            with patch.object(handoff, 'checkout_root', return_value=None), \
                 patch.object(handoff, 'native_binary', return_value=executable), \
                 patch.object(handoff.os, 'name', 'nt'), \
                 patch.object(handoff.subprocess, 'CREATE_NEW_CONSOLE', 16, create=True), \
                 patch.object(handoff.subprocess, 'Popen', side_effect=[first, second]) as launch:
                handoff.command(hub, ('start',))
                hub.workspace = b
                handoff.command(hub, ('start',))
                hub.workspace = a
                handoff.command(hub, ('start',))
            self.assertEqual(launch.call_count, 2)
            self.assertEqual([call.args[0][2] for call in launch.call_args_list], [str(a), str(b)])
            self.assertIn('PID 101', '\n'.join(hub._show_list.call_args.args[1]))
            first.terminate.assert_not_called()
            second.terminate.assert_not_called()

    def test_start_opens_console_with_literal_argv_and_does_not_duplicate(self):
        with tempfile.TemporaryDirectory(prefix="cofai's review ") as folder:
            root = Path(folder)
            executable = root / 'host.exe'
            executable.touch()
            hub = SimpleNamespace(_show_list=Mock())
            process = Mock(pid=123, poll=Mock(return_value=None))
            with patch.object(handoff, 'checkout_root', return_value=root), \
                 patch.object(handoff, 'resource_path', return_value=root / 'scripts'), \
                 patch.object(handoff, 'native_binary', return_value=executable), \
                 patch.object(handoff.os, 'name', 'nt'), \
                 patch.object(handoff.subprocess, 'CREATE_NEW_CONSOLE', 16, create=True), \
                 patch.object(handoff.subprocess, 'Popen', return_value=process) as launch, \
                 patch.object(handoff.subprocess, 'run') as run:
                handoff.command(hub, ('start',))
                self.assertIn('No request was created', '\n'.join(hub._show_list.call_args.args[1]))
                handoff.command(hub, ('start',))
            launch.assert_called_once_with(
                [str(executable), 'host', str(root), handoff.sys.executable, '--probes', str(root)],
                cwd=str(root), creationflags=16, close_fds=True)
            run.assert_not_called()

    def test_start_launch_failure_does_not_claim_success(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            executable = root / 'host.exe'
            executable.touch()
            hub = SimpleNamespace(_show_list=Mock())
            with patch.object(handoff, 'checkout_root', return_value=root), \
                 patch.object(handoff, 'native_binary', return_value=executable), \
                 patch.object(handoff.os, 'name', 'nt'), \
                 patch.object(handoff.subprocess, 'CREATE_NEW_CONSOLE', 16, create=True), \
                 patch.object(handoff.subprocess, 'Popen', side_effect=OSError('unavailable')):
                with self.assertRaisesRegex(ValueError, 'Could not open'):
                    handoff.command(hub, ('start',))
            hub._show_list.assert_not_called()
            self.assertFalse(hasattr(hub, '_verification_host_process'))

    def test_list_renders_states_and_partial_notice_without_running_host(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            executable = root / 'host.exe'
            executable.touch()
            hub = SimpleNamespace(_show_list=Mock())
            result = SimpleNamespace(returncode=0, stdout=json.dumps({'requests': [
                {'id': '1-2', 'check': 'kiro-startup', 'state': 'pending'},
                {'id': '1-3', 'state': 'invalid'}], 'truncated': True}).encode())
            with patch.object(handoff, 'checkout_root', return_value=root), \
                 patch.object(handoff, 'native_binary', return_value=executable), \
                 patch.object(handoff.subprocess, 'run', return_value=result) as run:
                handoff.command(hub, ('list',))
            self.assertEqual(run.call_args.args[0], [str(executable), 'list', str(root)])
            display = '\n'.join(hub._show_list.call_args.args[1])
            self.assertIn('1-2 | kiro-startup | pending', display)
            self.assertIn('1-3 | unknown check | invalid', display)
            self.assertIn('Partial listing', display)
            self.assertIn('does not execute', display)

    def test_host_displays_quoted_command_without_launching(self):
        with tempfile.TemporaryDirectory(prefix="cofai's verification ") as folder:
            root = Path(folder)
            executable = root / 'cofai-verification-host.exe'
            executable.touch()
            hub = SimpleNamespace(_show_list=Mock())
            with patch.object(handoff, 'checkout_root', return_value=root), \
                 patch.object(handoff, 'native_binary', return_value=executable), \
                 patch.object(handoff.subprocess, 'run') as run:
                handoff.command(hub, ('host',))
            run.assert_not_called()
            display = '\n'.join(hub._show_list.call_args.args[1])
            self.assertIn("cofai''s verification", display)
            self.assertIn('RUN ID', display)
            self.assertIn('has not started', display)

    def test_request_is_fixed_argv_and_not_host_execution(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            executable = root / 'host.exe'
            executable.touch()
            hub = SimpleNamespace(_show_list=Mock())
            result = SimpleNamespace(returncode=0, stdout=json.dumps({'id': 'job-123'}).encode())
            with patch.object(handoff, 'checkout_root', return_value=root), \
                 patch.object(handoff, 'native_binary', return_value=executable), \
                 patch.object(handoff.subprocess, 'run', return_value=result) as run:
                handoff.command(hub, ('request', 'kiro-startup'))
            self.assertEqual(run.call_args.args[0], [str(executable), 'request', str(root), 'kiro-startup'])
            self.assertNotIn('shell', run.call_args.kwargs)
            self.assertIn('/verify status job-123', hub._show_list.call_args.args[1])

    def test_invalid_check_does_not_launch(self):
        hub = SimpleNamespace(_show_list=Mock())
        with patch.object(handoff.subprocess, 'run') as run:
            for args in [('request', 'shell'), ('request', 'claude-startup'), ('host', 'extra')]:
                with self.assertRaises(ValueError):
                    handoff.command(hub, args)
            run.assert_not_called()

    def test_installed_host_separates_workspace_queue_from_shipped_probes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            workspace = root / 'untrusted workspace'
            workspace.mkdir()
            resources = root / 'installed resources'
            resources.mkdir()
            executable = root / 'host.exe'
            executable.touch()
            hub = SimpleNamespace(workspace=workspace, _show_list=Mock())
            with patch.object(handoff, 'checkout_root', return_value=None), \
                 patch.object(handoff, 'resource_path', return_value=resources / 'scripts'), \
                 patch.object(handoff, 'native_binary', return_value=executable), \
                 patch.object(handoff.subprocess, 'run') as run:
                handoff.command(hub, ('host',))
            invocation = hub._show_list.call_args.args[1][1]
            self.assertIn(handoff.powershell_quote(workspace), invocation)
            self.assertIn("'--probes' " + handoff.powershell_quote(resources), invocation)
            run.assert_not_called()

    def test_timeout_reports_unknown_and_does_not_retry(self):
        with tempfile.TemporaryDirectory() as folder:
            executable = Path(folder) / 'host.exe'
            executable.touch()
            with patch.object(handoff, 'checkout_root', return_value=Path(folder)), \
                 patch.object(handoff, 'native_binary', return_value=executable), \
                 patch.object(handoff.subprocess, 'run', side_effect=subprocess.TimeoutExpired('request', 10)) as run:
                with self.assertRaisesRegex(ValueError, 'outcome unknown'):
                    handoff.command(SimpleNamespace(), ('request', 'codex-startup'))
            run.assert_called_once()

    def test_help_available_without_session_or_provider(self):
        with tempfile.TemporaryDirectory() as folder:
            hub = Hub(Path(folder))
            try:
                with patch.object(hub.manager, 'send') as send:
                    self.assertTrue(hub.submit('/verify'), hub.notice)
                    self.assertIn('/verify host', '\n'.join(hub.system_lines))
                    self.assertFalse(hub.manager.sessions)
                    send.assert_not_called()
            finally:
                hub.close()
