import os
import queue
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from companion_cli.hub.provider_homes import load_provider_homes, provider_home_environment, set_provider_home
from companion_cli.hub.providers import Provider
from companion_cli.hub.transport import JsonRpcProcess
from companion_cli.hub.terminal import Hub
from companion_cli.storage.store import CompanionError


class ProviderHomeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.home = self.root / "provider config with spaces"
        self.home.mkdir()
        self.path = self.root / "settings" / "provider-homes.json"
        patcher = patch("companion_cli.hub.provider_homes.homes_path", return_value=self.path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_doctor_reports_local_file_and_profile_checks_without_starting_provider(self):
        hub = Hub(self.root, command_backend_executable=self.root / 'missing-backend.exe')
        providers = {
            'kiro': Provider('kiro', sys.executable, 'acp', builtin_kiro=True),
            'broken': Provider('broken', str(self.root / 'missing.exe'), 'acp'),
        }
        try:
            with patch('companion_cli.hub.terminal.load_providers', return_value=providers), \
                 patch('companion_cli.hub.terminal.load_provider_homes', return_value={'kiro': str(self.root / 'missing-home')}), \
                 patch('companion_cli.hub.terminal.windows_profile_lookup', return_value=('unavailable', 0x80070002)), \
                 patch.object(hub.manager, 'add') as add, patch.object(hub.manager, 'send') as send:
                self.assertTrue(hub.submit('/doctor'), hub.notice)
                output = '\n'.join(hub.system_lines)
                self.assertIn('kiro (acp): file found', output)
                self.assertIn('broken (acp): missing', output)
                self.assertIn('Rust command backend file missing', output)
                self.assertIn('Windows profile lookup failed (0x80070002)', output)
                self.assertIn('does not repair the Windows profile lookup', output)
                self.assertIn('kiro: configured home directory is missing', output)
                self.assertIn('does not verify startup, login or model access', output)
                add.assert_not_called()
                send.assert_not_called()
                self.assertEqual(hub.workspace, self.root.resolve())
        finally:
            hub.close()

    def test_doctor_can_report_invalid_home_settings_without_losing_other_checks(self):
        hub = Hub(self.root)
        try:
            with patch('companion_cli.hub.terminal.load_providers', return_value={}), \
                 patch('companion_cli.hub.terminal.load_provider_homes', side_effect=CompanionError('Invalid provider home settings')):
                self.assertTrue(hub.submit('/doctor'), hub.notice)
                output = '\n'.join(hub.system_lines)
                self.assertIn('Provider home settings could not be read', output)
                self.assertIn('Invalid provider home settings', output)
                self.assertIn('None found', output)
        finally:
            hub.close()

    def test_doctor_reports_invalid_registry_and_missing_rust_service(self):
        hub = Hub(self.root)
        try:
            with patch('companion_cli.hub.terminal.load_providers', side_effect=ValueError('Invalid provider configuration')), \
                 patch('companion_cli.hub.terminal.load_provider_homes', return_value={}), \
                 patch.dict(os.environ, {'COFAI_EXPERIMENTAL_RUST_PROVIDER_SERVICE': str(self.root / 'missing.exe')}), \
                 patch.object(hub.manager, 'add') as add:
                self.assertTrue(hub.submit('/transport environment'), hub.notice)
                self.assertTrue(hub.submit('/doctor'), hub.notice)
                output = '\n'.join(hub.system_lines)
                self.assertIn('Provider configuration could not be read: Invalid provider configuration', output)
                self.assertIn('Rust provider service file missing or invalid', output)
                self.assertNotIn('None found', output)
                self.assertIn(f'Workspace: {self.root.resolve()}', output)
                add.assert_not_called()
        finally:
            hub.close()

    def test_set_list_and_restore_default_without_creating_user_directory(self):
        set_provider_home("Codex", str(self.home))
        self.assertEqual(load_provider_homes(), {"codex": str(self.home.resolve())})
        with self.assertRaisesRegex(ValueError, "does not exist"):
            set_provider_home("kiro", str(self.root / "missing"))
        self.assertFalse((self.root / "missing").exists())
        set_provider_home("codex", None)
        self.assertEqual(load_provider_homes(), {})

    def test_size_limit_counts_actual_windows_newlines_and_preserves_old_settings(self):
        from companion_cli.storage.store import json_storage_size
        set_provider_home('codex', str(self.home))
        before = self.path.read_bytes()
        document = {'version': 1, 'homes': {'codex': str(self.home.resolve()), 'kiro': str(self.home.resolve())}}
        actual_size = json_storage_size(document)
        self.assertGreater(actual_size, len(before))
        with patch('companion_cli.hub.provider_homes._MAX_BYTES', actual_size - 1):
            with self.assertRaisesRegex(CompanionError, 'size limit'):
                set_provider_home('kiro', str(self.home))
        self.assertEqual(self.path.read_bytes(), before)

    def test_invalid_or_corrupted_settings_fail_without_overwriting(self):
        with self.assertRaises(ValueError):
            set_provider_home("bad name", str(self.home))
        with self.assertRaises(ValueError):
            set_provider_home("codex", "relative/path")
        self.path.parent.mkdir(parents=True)
        original = '{"version":1,"homes":{"codex":"relative"}}'
        self.path.write_text(original, encoding="utf-8")
        with self.assertRaises(CompanionError):
            set_provider_home("kiro", str(self.home))
        self.assertEqual(self.path.read_text(encoding="utf-8"), original)

    def test_home_settings_never_write_a_file_larger_than_the_read_limit(self):
        with patch("companion_cli.hub.provider_homes._MAX_BYTES", 40):
            with self.assertRaisesRegex(CompanionError, "size limit"):
                set_provider_home("codex", str(self.home))
        self.assertFalse(self.path.exists())

    def test_provider_specific_child_environment(self):
        codex = Provider("codex", sys.executable, "codex")
        claude = Provider("claude", sys.executable, "claude")
        kiro = Provider("kiro", sys.executable, "acp", ("acp",), True)
        custom = Provider("custom", sys.executable, "acp")
        self.assertEqual(provider_home_environment(codex, str(self.home)), {"CODEX_HOME": str(self.home.resolve())})
        self.assertEqual(provider_home_environment(claude, str(self.home)), {"CLAUDE_CONFIG_DIR": str(self.home.resolve())})
        self.assertEqual(provider_home_environment(kiro, str(self.home)), {"KIRO_HOME": str(self.home.resolve())})
        self.assertEqual(provider_home_environment(custom, str(self.home))["HOME"], str(self.home.resolve()))
        self.assertEqual(provider_home_environment(codex, None), {})

    def test_kiro_home_help_reports_failed_windows_profile_lookup_without_path(self):
        provider = Provider("kiro", sys.executable, "acp", ("acp",), True)
        hub = Hub(self.root)
        try:
            with patch("companion_cli.hub.terminal.load_providers", return_value={"kiro": provider}), \
                 patch("companion_cli.hub.terminal.load_provider_homes", return_value={}), \
                 patch("companion_cli.hub.terminal.windows_profile_lookup", return_value=("unavailable", 0x80070002)):
                self.assertTrue(hub.submit("/provider home kiro"), hub.notice)
                self.assertIn("Windows profile folder lookup failed (0x80070002)", hub.system_lines[-1])
                self.assertIn("may affect Kiro", hub.system_lines[-1])
        finally:
            hub.close()

    def test_environment_is_applied_only_to_child_process(self):
        key = "COFAI_TEST_PROVIDER_DIRECTORY"
        before = os.environ.get(key)
        fixture = "import json,os; print(json.dumps({'method':'probe','params':{'value':os.environ.get('COFAI_TEST_PROVIDER_DIRECTORY')}}),flush=True)"
        process = JsonRpcProcess([sys.executable, "-u", "-c", fixture], self.root,
                                 env_overrides={key: str(self.home)})
        try:
            process.start()
            event = process.events.get(timeout=5)
            self.assertEqual(event["params"]["value"], str(self.home))
            self.assertEqual(os.environ.get(key), before)
        finally:
            process.close()

    def test_default_preserves_the_parent_provider_environment(self):
        key = "COFAI_TEST_INHERITED_DIRECTORY"
        fixture = "import json,os; print(json.dumps({'method':'probe','params':{'value':os.environ.get('COFAI_TEST_INHERITED_DIRECTORY')}}),flush=True)"
        with patch.dict(os.environ, {key: str(self.home)}):
            process = JsonRpcProcess([sys.executable, "-u", "-c", fixture], self.root, env_overrides={})
            try:
                process.start()
                self.assertEqual(process.events.get(timeout=5)["params"]["value"], str(self.home))
            finally:
                process.close()

    def test_new_session_checks_directory_still_exists(self):
        provider = Provider("codex", sys.executable, "codex")
        set_provider_home("codex", str(self.home))
        self.home.rmdir()
        with self.assertRaisesRegex(ValueError, "does not exist"):
            provider_home_environment(provider, load_provider_homes()["codex"])

    def test_hub_sets_inspects_and_resets_home_for_new_sessions(self):
        provider = Provider("codex", sys.executable, "codex")
        hub = Hub(self.root)
        launched = []
        def capture(name, factory, provider):
            launched.append(factory())
            hub.manager.sessions[name] = SimpleNamespace(status="starting", events=queue.Queue())
        with patch("companion_cli.hub.terminal.load_providers", return_value={"codex": provider}), patch.object(hub.manager, "add", side_effect=capture):
            self.assertTrue(hub.submit(f'/provider home codex "{self.home}"'))
            self.assertTrue(hub.submit("/provider home codex"))
            self.assertIn(str(self.home.resolve()), hub.system_lines[-1])
            self.assertTrue(hub.submit("/agent new codex first"))
            self.assertEqual(launched[0].transport.env_overrides, {"CODEX_HOME": str(self.home.resolve())})
            self.assertTrue(hub.submit("/provider home codex --default"))
            self.assertTrue(hub.submit("/agent new codex second"))
            self.assertEqual(launched[1].transport.env_overrides, {})
            self.assertEqual(launched[0].transport.env_overrides, {"CODEX_HOME": str(self.home.resolve())})

    def test_home_error_points_to_provider_specific_help(self):
        from collections import deque
        hub = Hub(self.root)
        hub.manager.sessions["reviewer"] = SimpleNamespace(status="disconnected", events=queue.Queue())
        hub.session_providers["reviewer"] = "codex"
        hub.lines["reviewer"] = deque()
        hub.manager.sessions["reviewer"].events.put({"type": "disconnected", "reason": "closed", "diagnostic": "Error: Could not find home directory"})
        with patch('companion_cli.hub.terminal.windows_profile_lookup', return_value=('available', None)):
            hub.poll()
        self.assertTrue(any('/provider home codex "ABSOLUTE-DIRECTORY"' in line for line in hub.lines["reviewer"]))

    def test_codex_only_doctor_explains_profile_failure_without_starting_provider(self):
        hub = Hub(self.root)
        try:
            with patch('companion_cli.hub.terminal.load_providers', return_value={'codex': Provider('codex', sys.executable, 'codex')}), \
                 patch('companion_cli.hub.terminal.windows_profile_lookup', return_value=('unavailable', 0x80070002)), \
                 patch.object(hub.manager, 'add') as add:
                self.assertTrue(hub.submit('/doctor'), hub.notice)
                output = '\n'.join(hub.system_lines)
                self.assertIn('probe-codex-startup.py', output)
                self.assertNotIn('probe-kiro-startup.py', output)
                self.assertIn('does not repair the Windows profile lookup', output)
                add.assert_not_called()
        finally:
            hub.close()

    def test_codex_disconnect_with_unavailable_profile_points_to_probe(self):
        from collections import deque
        hub = Hub(self.root)
        hub.manager.sessions['reviewer'] = SimpleNamespace(status='disconnected', events=queue.Queue())
        hub.session_providers['reviewer'] = 'codex'
        hub.lines['reviewer'] = deque()
        hub.manager.sessions['reviewer'].events.put({'type': 'disconnected', 'reason': 'closed',
                                                   'diagnostic': 'Error: Could not find home directory'})
        with patch('companion_cli.hub.terminal.windows_profile_lookup', return_value=('unavailable', 0x80070002)):
            hub.poll()
        output = '\n'.join(hub.lines['reviewer'])
        self.assertIn('probe-codex-startup.py', output)
        self.assertNotIn('ABSOLUTE-DIRECTORY', output)

    def test_kiro_profile_failure_does_not_prescribe_another_home(self):
        from collections import deque
        hub = Hub(self.root)
        hub.manager.sessions['reviewer'] = SimpleNamespace(status='disconnected', events=queue.Queue())
        hub.session_providers['reviewer'] = 'kiro'
        hub.lines['reviewer'] = deque()
        hub.manager.sessions['reviewer'].events.put({'type': 'disconnected', 'reason': 'closed',
                                                   'diagnostic': 'error: home directory not found'})
        with patch('companion_cli.hub.terminal.windows_profile_lookup', return_value=('unavailable', 0x80070002)):
            hub.poll()
        output = '\n'.join(hub.lines['reviewer'])
        self.assertIn('normal Windows terminal', output)
        self.assertNotIn('ABSOLUTE-DIRECTORY', output)
