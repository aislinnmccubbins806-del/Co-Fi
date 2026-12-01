import copy
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('filmcraft_verifier', Path(__file__).resolve().parents[2] / 'scripts/verify-filmcraft-native.py')
verifier = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verifier)


class FilmCraftVerificationTests(unittest.TestCase):
    def test_empty_or_changed_timeline_cannot_pass_creation_check(self):
        valid = {'sequence': {'name': 'Cof-Ai sequence', 'durationFrames': 24,
                             'settings': {'width': 64, 'height': 64},
                             'video': [{'items': [{'id': 4}]}]}}
        self.assertEqual(verifier.check_sequence(valid), valid['sequence'])
        for field, value in [('durationFrames', 0), ('name', 'Wrong project'), ('video', [{'items': []}])]:
            invalid = copy.deepcopy(valid)
            invalid['sequence'][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                verifier.check_sequence(invalid)
        invalid = copy.deepcopy(valid)
        invalid['sequence']['settings']['width'] = 1920
        with self.assertRaises(ValueError):
            verifier.check_sequence(invalid)
