"""Declarative bridge validation, without importing or emulating Blender."""
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('cofai_blender_bridge', ROOT / 'scripts/creative/blender_bridge.py')
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)


class BlenderBridgeTests(unittest.TestCase):
    def scene(self):
        return json.loads((ROOT / 'scripts/creative/blender-scene-example.json').read_text(encoding='utf-8'))

    def test_sample_validates_and_arbitrary_code_or_unbounded_scene_is_rejected(self):
        self.assertEqual(bridge.validate_scene(self.scene())['version'], 1)
        for mutate in (lambda s: s.update(python='import os'),
                       lambda s: s['render'].update(width=100000),
                       lambda s: s['objects'][0].update(primitive='script'),
                       lambda s: s['objects'][0].update(scale=[True, 1, 1]),
                       lambda s: s['lights'][0].update(name='Ground'),
                       lambda s: s['camera'].update(look_at=s['camera']['location'])):
            value = copy.deepcopy(self.scene())
            mutate(value)
            with self.assertRaises(ValueError):
                bridge.validate_scene(value)

    def test_review_hash_and_workspace_paths_are_checked_before_any_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            source, output = root / 'scene.json', root / 'output'
            raw = json.dumps(self.scene()).encode('utf-8')
            source.write_bytes(raw)
            digest = hashlib.sha256(raw).hexdigest()
            scene, target = bridge.load_reviewed_scene(str(source), str(output), digest, root)
            self.assertEqual(target, output)
            self.assertEqual(scene, self.scene())
            self.assertFalse(output.exists())
            if os.name == 'nt':
                _, target = bridge.load_reviewed_scene('\\\\?\\' + str(source), '\\\\?\\' + str(output), digest, root)
                self.assertEqual(target, output)
            source.write_bytes(raw + b' ')
            with self.assertRaisesRegex(ValueError, 'changed after review'):
                bridge.load_reviewed_scene(str(source), str(output), digest, root)
            source.write_bytes(raw)
            output.mkdir()
            with self.assertRaisesRegex(ValueError, 'already exists'):
                bridge.load_reviewed_scene(str(source), str(output), digest, root)
            with self.assertRaises(ValueError):
                bridge.load_reviewed_scene(str(source), str(root.parent / 'outside'), digest, root)

    def test_invalid_digest_and_oversized_input_do_not_create_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            source, output = root / 'scene.json', root / 'output'
            source.write_bytes(b'x' * (bridge.MAX_SCENE_BYTES + 1))
            with self.assertRaises(ValueError):
                bridge.load_reviewed_scene(str(source), str(output), 'not-a-hash', root)
            with self.assertRaisesRegex(ValueError, 'size limit'):
                bridge.load_reviewed_scene(str(source), str(output), '0' * 64, root)
            self.assertFalse(output.exists())
