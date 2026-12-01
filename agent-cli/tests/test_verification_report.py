"""Inspect reports through the hub and actual Rust validator without a provider."""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from companion_cli.hub.terminal import Hub

@unittest.skipUnless(os.environ.get('COFAI_RUST_BACKEND_TEST'), 'Rust backend not configured')
class VerificationReportTests(unittest.TestCase):
    def test_codex_startup_report_accepts_thread_step_without_certifying_model(self):
        from companion_cli.hub.rust_command_backend import RustCommandBackend
        with tempfile.TemporaryDirectory() as directory:
            backend = RustCommandBackend(Path(os.environ['COFAI_RUST_BACKEND_TEST']), Path(directory))
            try:
                backend.start()
                report = {'version': 1, 'check': 'codex_startup', 'provider': 'codex',
                          'scope': 'local_process', 'profile_lookup': 'unknown', 'model_prompt_sent': False,
                          'steps': [{'name': name, 'status': 'passed'} for name in
                                    ('process_start', 'initialize', 'thread_start', 'cleanup')]}
                result = backend.transport.request('verification.inspect', {'report': report})
                self.assertEqual(result['startup_status'], 'passed')
                self.assertEqual(result['evidence'], 'imported_report')
                self.assertFalse(result['model_prompt_sent'])
            finally:
                backend.close()

    def test_failed_report_is_labeled_and_does_not_start_sessions(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            report = {'version': 1, 'check': 'acp_startup', 'provider': 'kiro',
                      'scope': 'local_process', 'profile_lookup': 'unavailable', 'model_prompt_sent': False,
                      'steps': [{'name': name, 'status': status} for name, status in
                                [('process_start', 'passed'), ('initialize', 'failed'),
                                 ('session_new', 'not_run'), ('cleanup', 'passed')]]}
            (root / 'report.json').write_text(json.dumps(report), encoding='utf-8')
            hub = Hub(root, command_backend_executable=Path(os.environ['COFAI_RUST_BACKEND_TEST']))
            try:
                self.assertTrue(hub.submit('/verify-report report.json'))
                deadline = time.monotonic() + 10
                while hub._verification_worker is not None and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(.01)
                self.assertIsNone(hub._verification_worker)
                output = '\n'.join(hub.system_lines)
                self.assertIn('startup: failed', output)
                self.assertIn('origin is not authenticated', output)
                self.assertEqual(hub.names(), [])
            finally:
                hub.close()
