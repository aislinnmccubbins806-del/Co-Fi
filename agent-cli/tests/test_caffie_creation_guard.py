import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

spec = importlib.util.spec_from_file_location('caffie_creation_check', Path(__file__).resolve().parents[2] / 'scripts/caffie_creation_check.py')
creation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(creation)


class CreationGuardTests(unittest.TestCase):
    def test_failed_review_records_decision_without_retry(self):
        manager = Mock()
        manager.respond_permission.side_effect = ValueError('Unknown or already answered approval')
        request = {'params': {'toolCall': {'title': 'frozen request'}}}
        reviews = []
        with self.assertRaisesRegex(RuntimeError, 'No replacement was approved'):
            creation.review_action(manager, SimpleNamespace(name='artist', status='ready'),
                                   4, request, reviews, lambda _: 'ALLOW')
        manager.respond_permission.assert_called_once_with('artist', 4, 'allow', expected_request=request)
        self.assertEqual(reviews[0]['status'], 'failed')
        self.assertTrue(reviews[0]['allowed'])
        self.assertGreaterEqual(reviews[0]['wait_seconds'], 0)

    def test_review_success_and_denial_record_delivery(self):
        for answer, choice in [('ALLOW', 'allow'), ('no', 'deny')]:
            manager = Mock()
            reviews = []
            request = {'params': {}}
            call = lambda: creation.review_action(manager, SimpleNamespace(name='artist'),
                                                  7, request, reviews, lambda _: answer)
            if choice == 'deny':
                with self.assertRaisesRegex(RuntimeError, 'Human denied'):
                    call()
            else:
                call()
            manager.respond_permission.assert_called_once_with('artist', 7, choice, expected_request=request)
            self.assertEqual(reviews[0]['status'], 'delivered')

    def test_exact_fixture_only_and_no_other_paths_or_operations(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for tool, arguments in creation.requests(root).items():
                self.assertEqual(creation.validate(json.dumps({'tool': tool, 'arguments': arguments}), root), tool)
            rejected = [
                {'tool': 'doc_export', 'arguments': {'format': 'png', 'path': str(root.parent / 'outside.png')}},
                {'tool': 'doc_save', 'arguments': {'path': str(root / 'other.pcraft')}},
                {'tool': 'command_run', 'arguments': {}},
                {'tool': 'doc_new', 'arguments': {'width': 10000, 'height': 10000}},
                {'tool': 'doc_inspect', 'arguments': {}, 'extra': 'ignored?'},
            ]
            for request in rejected:
                with self.subTest(request=request), self.assertRaises(ValueError):
                    creation.validate(json.dumps(request), root)

    def test_artifacts_are_required_and_wrong_png_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaises(ValueError):
                creation.verify_artifacts(root)
            (root / 'image.pcraft').write_bytes(b'test native file')
            (root / 'image.png').write_bytes(b'not a PNG')
            with self.assertRaises(ValueError):
                creation.verify_artifacts(root)
