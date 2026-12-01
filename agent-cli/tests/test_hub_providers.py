import json
import tempfile
import unittest
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from companion_cli.hub.providers import load_providers, remove_provider, save_provider, validate_provider


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.discovery = patch("companion_cli.hub.providers.find_claude_executable", return_value=None)
        self.discovery.start()
        self.addCleanup(self.discovery.stop)
        self.opencode_discovery = patch("companion_cli.hub.providers.find_opencode_executable", return_value=None)
        self.opencode_discovery.start()
        self.addCleanup(self.opencode_discovery.stop)

    def test_discovered_opencode_uses_acp_and_explicit_override_wins(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            executable = root / "opencode.exe"
            executable.touch()
            replacement = root / "custom.exe"
            replacement.touch()
            with patch("companion_cli.hub.providers.registry_path", return_value=root / "providers.json"), \
                 patch("companion_cli.hub.providers.shutil.which", return_value=None), \
                 patch("companion_cli.hub.providers.find_opencode_executable", return_value=str(executable)):
                provider = load_providers()["opencode"]
                self.assertEqual((provider.protocol, provider.args), ("acp", ("acp",)))
                self.assertTrue(provider.builtin_opencode)
                save_provider("opencode", str(replacement), "acp", ("custom-stdio",))
                provider = load_providers()["opencode"]
                self.assertEqual(provider.executable, str(replacement.resolve()))
                self.assertEqual(provider.args, ("custom-stdio",))
                self.assertFalse(provider.builtin_opencode)

    def test_opencode_discovery_prefers_native_workspace_binary_to_batch_shim(self):
        import os
        from companion_cli.hub import providers
        self.opencode_discovery.stop()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            executable = root / ".tools" / "opencode-home" / ".opencode" / "bin" / ("opencode.exe" if os.name == "nt" else "opencode")
            executable.parent.mkdir(parents=True)
            executable.touch()
            with patch.object(providers, "checkout_root", return_value=root), \
                 patch.object(providers.shutil, "which", return_value=str(root / "opencode.cmd")), \
                 patch.dict(os.environ, {"USERPROFILE" if os.name == "nt" else "HOME": str(root / "profile")}):
                self.assertEqual(Path(providers.find_opencode_executable()), executable)

    def test_remove_registration_preserves_executable_and_autodetection(self):
        from companion_cli.hub.terminal import Hub
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            executable = root / "agent.exe"
            executable.touch()
            with patch("companion_cli.hub.providers.registry_path", return_value=root / "providers.json"), patch("companion_cli.hub.providers.shutil.which", side_effect=lambda command: str(executable) if command == "codex" else None):
                save_provider("codex", str(executable), "acp")
                save_provider("reviewer", str(executable), "acp")
                hub = Hub(root)
                self.assertTrue(hub.submit("/provider remove CODEX"))
                self.assertIn("Automatically detected", hub.notice)
                self.assertEqual(load_providers()["codex"].protocol, "codex")
                self.assertTrue(remove_provider("REVIEWER"))
                self.assertFalse(remove_provider("reviewer"))
                self.assertTrue(executable.is_file())
                self.assertEqual(set(load_providers()), {"codex"})
                self.assertFalse(hub.submit("/provider remove reviewer"))

    def test_registered_kiro_override_uses_exact_configured_arguments(self):
        import queue
        from types import SimpleNamespace
        from companion_cli.hub.terminal import Hub
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch("companion_cli.hub.providers.registry_path", return_value=root / "providers.json"), patch("companion_cli.hub.providers.shutil.which", side_effect=lambda name: sys.executable if name == "kiro-cli" else None):
                builtin = load_providers()["kiro"]
                self.assertEqual(builtin.args, ("acp", "--agent-engine", "v1"))
                self.assertTrue(builtin.builtin_kiro)
                hub = Hub(root)
                launched = []
                def capture(name, factory, provider):
                    launched.append(factory())
                    hub.manager.sessions[name] = SimpleNamespace(status="starting", events=queue.Queue())
                with patch.object(hub.manager, "add", side_effect=capture):
                    self.assertTrue(hub.submit("/agent new kiro builtin"))
                    self.assertEqual(launched[0].transport.argv, [sys.executable, "acp", "--agent-engine", "v1"])
                save_provider("kiro", sys.executable, "acp")
                override = load_providers()["kiro"]
                self.assertEqual(override.args, ())
                self.assertFalse(override.builtin_kiro)
                hub = Hub(root)
                launched = []
                def capture(name, factory, provider):
                    launched.append(factory())
                    hub.manager.sessions[name] = SimpleNamespace(status="starting", events=queue.Queue())
                with patch.object(hub.manager, "add", side_effect=capture):
                    self.assertTrue(hub.submit("/agent new kiro reviewer"))
                    self.assertEqual(launched[0].transport.argv, [sys.executable])
                    self.assertFalse(hub.submit("/agent new kiro another --model example"))

    def test_simultaneous_processes_preserve_provider_registrations(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            executable = root / "agent.exe"
            executable.touch()
            registry = root / "providers.json"
            script = (
                "import sys\n"
                "from pathlib import Path\n"
                "from companion_cli.hub import providers\n"
                "providers.registry_path=lambda: Path(sys.argv[1])\n"
                "sys.stdin.readline()\n"
                "for i in range(15): providers.save_provider(sys.argv[3]+str(i),sys.argv[2],'acp')\n"
            )
            workers = [subprocess.Popen([sys.executable, "-c", script, str(registry), str(executable), prefix],
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                       for prefix in ("a", "b")]
            try:
                for worker in workers:
                    worker.stdin.write("go\n")
                    worker.stdin.flush()
                for worker in workers:
                    _, stderr = worker.communicate(timeout=20)
                    self.assertEqual(worker.returncode, 0, stderr)
                with patch("companion_cli.hub.providers.registry_path", return_value=registry), patch("companion_cli.hub.providers.shutil.which", return_value=None):
                    self.assertEqual(set(load_providers()), {prefix + str(i) for prefix in ("a", "b") for i in range(15)})
            finally:
                for worker in workers:
                    if worker.poll() is None:
                        worker.kill()
                        worker.communicate()

    def test_discovered_batch_launcher_is_marked_unsupported(self):
        from companion_cli.hub.terminal import Hub
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            batch = root / "codex.cmd"
            batch.touch()
            with patch("companion_cli.hub.providers.registry_path", return_value=root / "providers.json"), patch("companion_cli.hub.providers.shutil.which", side_effect=lambda command: str(batch) if command == "codex" else None):
                hub = Hub(root)
                self.assertTrue(hub.submit("/providers"))
                self.assertIn("batch launcher unsupported", hub.system_lines[-1])
                with patch.object(hub.manager, "add") as add:
                    self.assertFalse(hub.submit("/agent new codex"))
                    add.assert_not_called()
                    self.assertIn("Batch scripts", hub.notice)

    def test_simultaneous_conflicting_creates_keep_the_first_registration(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            registry = root / "providers.json"
            executables = [root / "first.exe", root / "second.exe"]
            for executable in executables:
                executable.touch()
            script = (
                "import sys\n"
                "from pathlib import Path\n"
                "from companion_cli.hub import providers\n"
                "providers.registry_path=lambda: Path(sys.argv[1])\n"
                "sys.stdin.readline()\n"
                "try:\n"
                " providers.save_provider('reviewer',sys.argv[2],'acp')\n"
                " print('created')\n"
                "except ValueError as error:\n"
                " if 'Provider exists' not in str(error): raise\n"
                " print('conflict')\n"
            )
            workers = [subprocess.Popen([sys.executable, "-c", script, str(registry), str(executable)],
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                       for executable in executables]
            try:
                for worker in workers:
                    worker.stdin.write("go\n")
                    worker.stdin.flush()
                results = [worker.communicate(timeout=20) for worker in workers]
                for worker, (_, stderr) in zip(workers, results):
                    self.assertEqual(worker.returncode, 0, stderr)
                self.assertEqual(sorted(stdout.strip() for stdout, _ in results), ["conflict", "created"])
                winner = next(index for index, (stdout, _) in enumerate(results) if stdout.strip() == "created")
                with patch("companion_cli.hub.providers.registry_path", return_value=registry), \
                     patch("companion_cli.hub.providers.shutil.which", return_value=None):
                    self.assertEqual(load_providers()["reviewer"].executable, str(executables[winner].resolve()))
            finally:
                for worker in workers:
                    if worker.poll() is None:
                        worker.kill()
                        worker.communicate()

    def test_missing_provider_does_not_block_other_provider_setup(self):
        from companion_cli.hub.terminal import Hub
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old = root / "old.exe"
            new = root / "new.exe"
            old.touch()
            new.touch()
            with patch("companion_cli.hub.providers.registry_path", return_value=root / "providers.json"), patch("companion_cli.hub.providers.shutil.which", return_value=None):
                save_provider("old", str(old), "acp")
                old.unlink()
                save_provider("new", str(new), "acp")
                self.assertEqual(set(load_providers()), {"old", "new"})
                hub = Hub(root)
                self.assertTrue(hub.submit("/providers"))
                self.assertIn("[file missing]", hub.system_lines[-1])
                with patch.object(hub.manager, "add") as add:
                    self.assertFalse(hub.submit("/agent new old"))
                    add.assert_not_called()
                    self.assertIn("not found", hub.notice)
                save_provider("old", str(new), "acp", replace=True)
                self.assertEqual(load_providers()["old"].executable, str(new.resolve()))

    def test_registry_round_trip_and_rejects_unsafe_entries(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            executable = root / "agent.exe"
            executable.touch()
            with patch("companion_cli.hub.providers.registry_path", return_value=root / "providers.json"), patch("companion_cli.hub.providers.shutil.which", return_value=None):
                save_provider("Reviewer", str(executable), "acp")
                self.assertEqual(load_providers()["reviewer"].executable, str(executable.resolve()))
                with self.assertRaises(ValueError):
                    save_provider("bad name", str(executable), "acp")
                with self.assertRaises(ValueError):
                    validate_provider("bad", "relative.exe", "acp")
                with self.assertRaises(ValueError):
                    validate_provider("bad", str(executable), "unknown")
                save_provider("custom", str(executable), "acp", ("serve-acp", "--stdio"))
                self.assertEqual(load_providers()["custom"].args, ("serve-acp", "--stdio"))
                with self.assertRaises(ValueError):
                    validate_provider("bad", str(executable), "acp", ["bad\x00argument"])
                save_provider("claude-custom", str(executable), "claude")
                self.assertEqual(load_providers()["claude-custom"].protocol, "claude")
                with self.assertRaises(ValueError):
                    save_provider("claude-custom", str(executable), "claude", ("--dangerous",))

    def test_provider_list_warns_about_saved_arguments_without_displaying_them(self):
        from companion_cli.hub.terminal import Hub
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            executable = root / "agent.exe"
            executable.touch()
            with patch("companion_cli.hub.providers.registry_path", return_value=root / "providers.json"), \
                 patch("companion_cli.hub.providers.shutil.which", return_value=None):
                save_provider("example", str(executable), "acp", ("test-private-value",))
                hub = Hub(root)
                try:
                    self.assertTrue(hub.submit("/providers"))
                    display = "\n".join(hub.system_lines)
                    self.assertIn("Provider arguments are saved locally; avoid secrets.", display)
                    self.assertNotIn("test-private-value", display)
                    self.assertTrue(hub.submit("/help"))
                    self.assertIn("Provider arguments are saved locally; avoid secrets.", "\n".join(hub.system_lines))
                finally:
                    hub.close()

    def test_hub_requires_explicit_replacement_and_preserves_acp_arguments(self):
        from companion_cli.hub.terminal import Hub
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first, second = root / "first.exe", root / "second.exe"
            first.touch()
            second.touch()
            registry = root / "providers.json"
            with patch("companion_cli.hub.providers.registry_path", return_value=registry), \
                 patch("companion_cli.hub.providers.shutil.which", return_value=None):
                hub = Hub(root)
                try:
                    self.assertTrue(hub.submit(f'/provider add reviewer "{first}" acp --replace'), hub.notice)
                    original = registry.read_bytes()
                    self.assertEqual(load_providers()["reviewer"].args, ("--replace",))
                    self.assertTrue(hub.submit(f'/provider add Reviewer "{first}" acp --replace'), hub.notice)
                    self.assertFalse(hub.submit(f'/provider add REVIEWER "{second}" acp --stdio'))
                    self.assertIn("--replace", hub.notice)
                    from types import SimpleNamespace
                    with patch("companion_cli.hub.terminal.shutil.get_terminal_size",
                               return_value=SimpleNamespace(columns=40, lines=24)):
                        self.assertIn("Provider exists /provider add --replace", hub.render())
                    self.assertEqual(registry.read_bytes(), original)
                    self.assertTrue(hub.submit(f'/provider add --replace reviewer "{second}" acp --stdio'), hub.notice)
                    updated = load_providers()["reviewer"]
                    self.assertEqual(updated.executable, str(second.resolve()))
                    self.assertEqual(updated.args, ("--stdio",))
                finally:
                    hub.close()

    def test_corrupt_or_oversized_registry_never_selects_or_overwrites_entries(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            executable = root / 'agent.exe'
            executable.touch()
            registry = root / 'providers.json'
            entry = {'name': 'Agent', 'executable': str(executable), 'protocol': 'acp', 'args': []}
            documents = [
                json.dumps({'version': 1, 'providers': [entry, {**entry, 'name': 'agent'}]}).encode(),
                json.dumps({'version': True, 'providers': []}).encode(),
                b'x' * 128_001,
                b'\xff',
            ]
            with patch('companion_cli.hub.providers.registry_path', return_value=registry), \
                 patch('companion_cli.hub.providers.shutil.which', return_value=None):
                for raw in documents:
                    with self.subTest(raw=raw[:30]):
                        registry.write_bytes(raw)
                        for operation in (load_providers, lambda: save_provider('new', str(executable), 'acp'),
                                          lambda: remove_provider('agent')):
                            with self.assertRaises(ValueError):
                                operation()
                            self.assertEqual(registry.read_bytes(), raw)

    def test_registration_limit_preserves_existing_entries(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            executable = root / 'agent.exe'
            executable.touch()
            registry = root / 'providers.json'
            entries = [{'name': f'agent{i}', 'executable': str(executable), 'protocol': 'acp'} for i in range(100)]
            registry.write_text(json.dumps({'version': 1, 'providers': entries}), encoding='utf-8')
            original = registry.read_bytes()
            with patch('companion_cli.hub.providers.registry_path', return_value=registry), \
                 patch('companion_cli.hub.providers.shutil.which', return_value=None):
                with self.assertRaisesRegex(ValueError, 'limit'):
                    save_provider('another', str(executable), 'acp')
                self.assertEqual(registry.read_bytes(), original)
                self.assertEqual(len(load_providers()), 100)

    def test_registration_byte_limit_does_not_write_unreadable_registry(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            executable = root / 'agent.exe'
            executable.touch()
            registry = root / 'providers.json'
            args = ['x' * 512] * 16
            entries = []
            for i in range(100):
                candidate = entries + [{'name': f'agent{i}', 'executable': str(executable.resolve()), 'protocol': 'acp', 'args': args}]
                encoded = (json.dumps({'version': 1, 'providers': candidate}, ensure_ascii=False, indent=2) + '\n').encode()
                if len(encoded) > 128_000:
                    break
                entries = candidate
            self.assertTrue(entries)
            original = (json.dumps({'version': 1, 'providers': entries}, ensure_ascii=False, indent=2) + '\n').encode()
            registry.write_bytes(original)
            with patch('companion_cli.hub.providers.registry_path', return_value=registry), \
                 patch('companion_cli.hub.providers.shutil.which', return_value=None):
                with self.assertRaisesRegex(ValueError, 'size limit'):
                    save_provider('another', str(executable), 'acp', tuple(args))
                self.assertEqual(registry.read_bytes(), original)
                self.assertEqual(len(load_providers()), len(entries))

    def test_registry_symlink_is_refused_before_reading(self):
        with tempfile.TemporaryDirectory() as directory:
            registry = Path(directory) / 'providers.json'
            with patch('companion_cli.hub.providers.registry_path', return_value=registry), \
                 patch('companion_cli.hub.providers.shutil.which', return_value=None), \
                 patch.object(Path, 'is_symlink', autospec=True, side_effect=lambda path: path == registry), \
                 patch.object(Path, 'open', side_effect=AssertionError('unexpected registry read')):
                with self.assertRaisesRegex(ValueError, 'symbolic-link'):
                    load_providers()

    def test_byte_limit_counts_the_actual_serialized_file(self):
        from companion_cli.storage.store import json_storage_size
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            executable = root / 'agent.exe'
            executable.touch()
            registry = root / 'providers.json'
            with patch('companion_cli.hub.providers.registry_path', return_value=registry), \
                 patch('companion_cli.hub.providers.shutil.which', return_value=None):
                save_provider('first', str(executable), 'acp')
                before = registry.read_bytes()
                document = json.loads(before)
                document['providers'].append({'name': 'second', 'executable': str(executable.resolve()), 'protocol': 'acp', 'args': []})
                actual_size = json_storage_size(document)
                self.assertGreater(actual_size, len(before))
                with patch('companion_cli.hub.providers._MAX_REGISTRY_BYTES', actual_size - 1):
                    with self.assertRaisesRegex(ValueError, 'size limit'):
                        save_provider('second', str(executable), 'acp')
                self.assertEqual(registry.read_bytes(), before)
