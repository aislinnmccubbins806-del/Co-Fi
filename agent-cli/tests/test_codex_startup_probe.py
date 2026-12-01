import contextlib
import importlib.util
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
from companion_cli.hub.providers import Provider

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('codex_probe', ROOT / 'scripts/probe-codex-startup.py')
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)

class CodexProbeTests(unittest.TestCase):
    def test_initialize_failure_reports_not_run_thread_and_cleanup(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.tools') as folder:
            root = Path(folder)
            (root / 'app-server').write_text('import sys\nsys.exit(1)\n')
            report = root / 'failure.json'
            with patch.object(probe, 'load_providers', return_value={'codex': Provider('codex', sys.executable, 'codex')}), \
                 patch.object(probe, 'load_provider_homes', return_value={}), \
                 patch.object(probe.Path, 'cwd', return_value=root), \
                 patch.object(sys, 'argv', ['probe', '--report', str(report)]), \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(probe.main(), 1)
            result = json.loads(report.read_text())
            self.assertEqual([s['status'] for s in result['steps']], ['passed', 'failed', 'not_run', 'passed'])
            self.assertFalse(result['model_prompt_sent'])

    def test_real_fixture_process_creates_startup_report_without_prompt(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.tools') as folder:
            root = Path(folder)
            shutil.copy2(ROOT / 'scripts/fixtures/codex_image_preview.py', root / 'app-server')
            report = root / 'report.json'
            provider = Provider('codex-reviewer', sys.executable, 'codex')
            with patch.object(probe, 'load_providers', return_value={'codex-reviewer': provider}), \
                 patch.object(probe, 'load_provider_homes', return_value={}), \
                 patch.object(probe, 'windows_profile_lookup', return_value=('unknown', None)), \
                 patch.object(probe.Path, 'cwd', return_value=root), \
                 patch.object(sys, 'argv', ['probe', '--provider', 'codex-reviewer', '--report', str(report)]), \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(probe.main(), 0)
                before = report.read_bytes()
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    probe.main()
                self.assertEqual(report.read_bytes(), before)
            data = json.loads(before)
            self.assertEqual(data['check'], 'codex_startup')
            self.assertEqual(data['provider'], 'codex-reviewer')
            self.assertEqual(data['profile_lookup'], 'unknown')
            self.assertFalse(data['model_prompt_sent'])
            self.assertTrue(all(step['status'] == 'passed' for step in data['steps']))
            requests = [json.loads(line) for line in (root / 'codex-protocol.jsonl').read_text().splitlines()]
            self.assertEqual([r['method'] for r in requests], ['initialize', 'initialized', 'thread/start'])
            self.assertNotIn('image-thread', before.decode())
