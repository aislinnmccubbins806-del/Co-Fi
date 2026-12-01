"""Session metadata is bounded, validated, and workspace scoped."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from companion_cli.hub.session_store import SavedSession, SessionStore
from companion_cli.storage.store import CompanionError


class SessionStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()
        self.data = self.root / "data"
        self.store = SessionStore(self.workspace, data_dir=self.data)

    def test_roundtrip_update_remove_contains_only_metadata(self):
        self.assertEqual(self.store.list(), [])
        self.store.save("Reviewer", "kiro", "sess-123")
        self.store.save("writer", "codex", "thread-456")
        self.assertEqual(self.store.list(), [SavedSession("Reviewer", "kiro", "sess-123"),
                                             SavedSession("writer", "codex", "thread-456")])
        self.store.save("reviewer", "kiro", "sess-new", replace=True)
        self.assertEqual(len(self.store.list()), 2)
        document = json.loads(self.store.path.read_text(encoding="utf-8"))
        self.assertEqual(set(document), {"version", "sessions"})
        self.assertTrue(all(set(record) == {"name", "provider", "session_id"} for record in document["sessions"]))
        self.assertTrue(self.store.remove("REVIEWER"))
        self.assertFalse(self.store.remove("missing"))
        self.assertEqual([item.name for item in self.store.list()], ["writer"])
        self.assertEqual(list(self.workspace.iterdir()), [])

    def test_different_session_needs_explicit_replacement(self):
        self.store.save("Reviewer", "kiro", "old-id")
        self.store.save("reviewer", "kiro", "old-id")
        for provider, session_id in (("kiro", "new-id"), ("codex", "old-id")):
            with self.subTest(provider=provider), self.assertRaisesRegex(CompanionError, "--replace"):
                self.store.save("REVIEWER", provider, session_id)
            self.assertEqual(self.store.list(), [SavedSession("reviewer", "kiro", "old-id")])
        self.store.save("REVIEWER", "codex", "new-id", replace=True)
        self.assertEqual(self.store.list(), [SavedSession("REVIEWER", "codex", "new-id")])

    def test_malformed_and_unexpected_fields_are_not_overwritten(self):
        self.data.mkdir()
        original = '{"version": 1, "sessions": [{"name":"x", "provider":"kiro", "session_id":"y", "transcript":"secret"}]}'
        self.store.path.write_text(original, encoding="utf-8")
        with self.assertRaises(CompanionError):
            self.store.list()
        with self.assertRaises(CompanionError):
            self.store.save("new", "kiro", "id")
        self.assertEqual(self.store.path.read_text(encoding="utf-8"), original)

    def test_input_and_size_limits(self):
        for args in (("", "kiro", "id"), ("name", "Kiro", "id"),
                     ("name\nother", "kiro", "id"), ("name", "kiro", "x" * 257)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.store.save(*args)
        self.data.mkdir()
        self.store.path.write_bytes(b"x" * 128_001)
        with self.assertRaises(CompanionError):
            self.store.list()

    def test_byte_limit_preserves_existing_multibyte_sessions(self):
        from companion_cli.storage.store import json_storage_size
        entries = []
        def entry(index):
            return {'name': f'{index:03d}' + '😀' * 77, 'provider': 'kiro', 'session_id': '😀' * 256}
        for index in range(100):
            candidate = entries + [entry(index)]
            if json_storage_size({'version': 1, 'sessions': candidate}) > 128_000:
                break
            entries = candidate
        self.assertGreater(len(entries), 1)
        self.assertLess(len(entries), 100)
        self.data.mkdir()
        document = {'version': 1, 'sessions': entries}
        from companion_cli.storage.store import write_json
        write_json(self.store.path, document)
        original = self.store.path.read_bytes()
        self.assertEqual(len(original), json_storage_size(document))
        next_entry = entry(len(entries))
        with self.assertRaisesRegex(CompanionError, 'size limit'):
            self.store.save(next_entry['name'], next_entry['provider'], next_entry['session_id'])
        self.assertEqual(self.store.path.read_bytes(), original)
        self.assertEqual(len(self.store.list()), len(entries))

    def test_provider_names_match_registry_rules(self):
        self.store.save("review", "2nd-agent", "session-1")
        self.assertEqual(self.store.list()[0].provider, "2nd-agent")

    def test_default_path_is_keyed_by_workspace_and_never_resumes(self):
        second = self.root / "other"
        second.mkdir()
        with patch("companion_cli.hub.session_store.workspace_data_dir", side_effect=lambda path: self.root / path.name):
            first_store = SessionStore(self.workspace)
            second_store = SessionStore(second)
            first_store.save("one", "codex", "thread-1")
            self.assertEqual(second_store.list(), [])
            self.assertEqual(first_store.list()[0].session_id, "thread-1")

    def test_simultaneous_processes_do_not_lose_updates(self):
        script = (
            "import sys\n"
            "from pathlib import Path\n"
            "from companion_cli.hub.session_store import SessionStore\n"
            "s=SessionStore(Path(sys.argv[1]),data_dir=Path(sys.argv[2]))\n"
            "sys.stdin.readline()\n"
            "for i in range(25): s.save(sys.argv[3]+str(i),'kiro','id-'+sys.argv[3]+str(i))\n"
        )
        workers = [subprocess.Popen([sys.executable, "-c", script, str(self.workspace), str(self.data), prefix],
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                   for prefix in ("a", "b")]
        try:
            for worker in workers:
                worker.stdin.write("go\n")
                worker.stdin.flush()
            for worker in workers:
                _, stderr = worker.communicate(timeout=20)
                self.assertEqual(worker.returncode, 0, stderr)
            names = {record.name for record in self.store.list()}
            self.assertEqual(names, {prefix + str(i) for prefix in ("a", "b") for i in range(25)})
            self.assertTrue(self.store.lock_path.exists())
        finally:
            for worker in workers:
                if worker.poll() is None:
                    worker.kill()
                    worker.communicate()

    def test_simultaneous_saves_to_same_name_do_not_silently_replace(self):
        script = (
            "import sys\n"
            "from pathlib import Path\n"
            "from companion_cli.hub.session_store import SessionStore\n"
            "from companion_cli.storage.store import CompanionError\n"
            "s=SessionStore(Path(sys.argv[1]),data_dir=Path(sys.argv[2]))\n"
            "sys.stdin.readline()\n"
            "try: s.save('same','kiro',sys.argv[3])\n"
            "except CompanionError: print('conflict',flush=True)\n"
            "else: print('saved',flush=True)\n"
        )
        workers = [subprocess.Popen([sys.executable, '-c', script, str(self.workspace), str(self.data), value],
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                   for value in ('first', 'second')]
        try:
            for worker in workers:
                worker.stdin.write('go\n')
                worker.stdin.flush()
            outputs = [worker.communicate(timeout=20) for worker in workers]
            self.assertTrue(all(worker.returncode == 0 for worker in workers), outputs)
            self.assertEqual(sorted(out.strip() for out, _ in outputs), ['conflict', 'saved'])
            winner = next(index for index, (out, _) in enumerate(outputs) if out.strip() == 'saved')
            self.assertEqual(self.store.list()[0].session_id, ('first', 'second')[winner])
        finally:
            for worker in workers:
                if worker.poll() is None:
                    worker.kill()
                    worker.communicate()

    def test_lock_timeout_preserves_lock_file_and_metadata(self):
        self.store.save("prior", "kiro", "session")
        script = (
            "import sys\n"
            "from pathlib import Path\n"
            "from companion_cli.hub.session_store import _workspace_write_lock\n"
            "with _workspace_write_lock(Path(sys.argv[1])):\n"
            " print('locked',flush=True)\n"
            " sys.stdin.readline()\n"
        )
        worker = subprocess.Popen([sys.executable, "-u", "-c", script, str(self.store.lock_path)],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            self.assertEqual(worker.stdout.readline().strip(), "locked")
            with patch("companion_cli.hub.session_store._LOCK_TIMEOUT_SECONDS", 0.1):
                with self.assertRaisesRegex(CompanionError, "busy"):
                    self.store.save("new", "kiro", "another")
            self.assertTrue(self.store.lock_path.exists())
            self.assertEqual(self.store.list(), [SavedSession("prior", "kiro", "session")])
        finally:
            worker.communicate(input="release\n", timeout=5)
