"""Validate the local pixel-art boundary and safe terminal fallback."""
import os
import json
import re
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from companion_cli.hub.pixel_art import clip_styled, load_presets, validate_half_block_frame, visible_width
from companion_cli.hub.terminal import Hub


class PixelArtTests(unittest.TestCase):
    def test_only_fixed_art_codes_and_bounded_glyphs_are_accepted(self):
        frame = {'version': 1, 'uses_color': True, 'uses_unicode': True,
                 'columns': 2, 'rows': 1, 'lines': ['\x1b[0;32;49m▀▄\x1b[0m']}
        line = validate_half_block_frame(frame)[0]
        self.assertEqual(visible_width(line), 2)
        self.assertEqual(visible_width(clip_styled(line, 1)), 1)
        for bad in ('\x1b]52;c;secret\x07▀▄', '\x1b[2J▀▄', '▀\n', '▀▄extra'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_half_block_frame({**frame, 'lines': [bad]})

    def test_validated_pixel_frames_fit_header_without_cutting_escapes(self):
        frame = {'version': 1, 'uses_color': True, 'uses_unicode': True,
                 'columns': 2, 'rows': 1, 'lines': ['\x1b[0;32;49m▀▄\x1b[0m']}
        art = validate_half_block_frame(frame)
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), color=True)
            hub._pixel_frames = (art, art)
            with patch('companion_cli.hub.terminal.shutil.get_terminal_size',
                       return_value=SimpleNamespace(columns=80, lines=24)):
                rendered = hub.render()
            stripped = re.sub(r'\x1b\[[0-9;]*[A-Za-z]', '', rendered)
            self.assertIn('▀▄', stripped)
            self.assertIn('CRYSTAL TRAIL', stripped)
            self.assertLessEqual(len(stripped.splitlines()), 24)
            self.assertTrue(all(len(line) < 80 for line in stripped.splitlines()))

    @unittest.skipUnless(os.environ.get('COFAI_PIXEL_ART_TEST'), 'Rust pixel-art adapter not configured')
    def test_installed_rust_adapter_renders_both_cached_presets(self):
        companion, crystal = load_presets(Path(os.environ['COFAI_PIXEL_ART_TEST']))
        self.assertEqual(len(companion), 5)
        self.assertEqual(len(crystal), 4)
        self.assertEqual(visible_width(companion[0]), 9)
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), color=True)
            hub._pixel_frames = companion, crystal
            with patch('companion_cli.hub.terminal.shutil.get_terminal_size',
                       return_value=SimpleNamespace(columns=80, lines=24)):
                rendered = hub.render()
            stripped = re.sub(r'\x1b\[[0-9;]*[A-Za-z]', '', rendered)
            self.assertIn('CRYSTAL TRAIL', stripped)
            self.assertTrue(all(len(line) < 80 for line in stripped.splitlines()))

    def test_background_loading_is_cached_for_redraws(self):
        art = ('\x1b[0;32;49m▀▄\x1b[0m',)
        with tempfile.TemporaryDirectory() as directory, \
             patch('sys.stdout', SimpleNamespace(isatty=lambda: True, encoding='utf-8')), \
             patch('pathlib.Path.is_file', return_value=True), \
             patch('companion_cli.hub.terminal.load_presets', return_value=(art, art)) as load:
            hub = Hub(Path(directory), color=True)
            deadline = time.monotonic() + 3
            while hub._pixel_frames is None and time.monotonic() < deadline:
                hub.poll()
                time.sleep(.01)
            self.assertIsNotNone(hub._pixel_frames)
            hub.render()
            hub.render()
            self.assertEqual(load.call_count, 1)

    @unittest.skipUnless(os.environ.get('COFAI_PIXEL_ART_TEST'), 'Rust pixel-art adapter not configured')
    def test_custom_crystal_is_rendered_and_unsafe_grids_are_rejected(self):
        executable = Path(os.environ['COFAI_PIXEL_ART_TEST'])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'crystal.json'
            sprite = {'version': 1, 'mode': 'half_block', 'pixels': ['4444444'] * 7}
            path.write_text(json.dumps(sprite), encoding='utf-8')
            companion, crystal = load_presets(executable, path)
            _, default = load_presets(executable)
            self.assertEqual(len(companion), 5)
            self.assertNotEqual(crystal, default)
            self.assertTrue(all(visible_width(line) == 7 for line in crystal))
            with patch.dict(os.environ, {'COFAI_CRYSTAL_ART': str(path)}), \
                 patch('sys.stdout', SimpleNamespace(isatty=lambda: True, encoding='utf-8')):
                hub = Hub(Path(directory), color=True)
                deadline = time.monotonic() + 5
                while hub._pixel_frames is None and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(.01)
                self.assertIsNotNone(hub._pixel_frames)
                self.assertEqual(hub._pixel_frames[1], crystal)
                with patch('companion_cli.hub.terminal.shutil.get_terminal_size',
                           return_value=SimpleNamespace(columns=80, lines=24)):
                    self.assertIn(crystal[0], hub.render())
            sprite['pixels'][0] = '\x1b]52;bad'
            path.write_text(json.dumps(sprite), encoding='utf-8')
            with self.assertRaises(ValueError):
                load_presets(executable, path)
            path.write_bytes(b' ' * 4097)
            with self.assertRaises(ValueError):
                load_presets(executable, path)

    def test_bad_custom_crystal_falls_back_and_reports_notice(self):
        art = ('\x1b[0;32;49m▀▄\x1b[0m',)
        with tempfile.TemporaryDirectory() as directory, \
             patch.dict(os.environ, {'COFAI_CRYSTAL_ART': 'missing.json'}), \
             patch('sys.stdout', SimpleNamespace(isatty=lambda: True, encoding='utf-8')), \
             patch('pathlib.Path.is_file', return_value=True), \
             patch('companion_cli.hub.terminal.load_presets', side_effect=[ValueError('bad'), (art, art)]) as load:
            hub = Hub(Path(directory), color=True)
            deadline = time.monotonic() + 3
            while hub._pixel_frames is None and time.monotonic() < deadline:
                hub.poll()
                time.sleep(.01)
            self.assertEqual(hub._pixel_frames, (art, art))
            self.assertIn('Custom crystal unavailable', hub.notice)
            self.assertEqual(load.call_count, 2)

    @unittest.skipUnless(os.environ.get('COFAI_PIXEL_ART_TEST'), 'Rust pixel-art adapter not configured')
    def test_art_command_loads_custom_and_restores_default_without_restart(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch.dict(os.environ, {'COFAI_CRYSTAL_ART': ''}), \
             patch('sys.stdout', SimpleNamespace(isatty=lambda: True, encoding='utf-8')):
            root = Path(directory)
            path = root / 'my crystal.json'
            path.write_text(json.dumps({'version': 1, 'mode': 'half_block', 'pixels': ['3333333'] * 7}), encoding='utf-8')
            hub = Hub(root, color=True)
            def finish_loading():
                deadline = time.monotonic() + 5
                while hub._pixel_loading and time.monotonic() < deadline:
                    hub.poll()
                    time.sleep(.01)
                self.assertFalse(hub._pixel_loading)
            finish_loading()
            default = hub._pixel_frames
            self.assertTrue(hub.submit('/art crystal "my crystal.json"'), hub.notice)
            finish_loading()
            custom = hub._pixel_frames
            self.assertNotEqual(custom, default)
            self.assertEqual(hub._pixel_source, str(path))
            self.assertTrue(hub.submit('/art crystal missing.json'))
            finish_loading()
            self.assertEqual(hub._pixel_frames, custom)
            self.assertIn('previous art retained', hub.notice)
            self.assertTrue(hub.submit('/art default'))
            finish_loading()
            self.assertEqual(hub._pixel_frames, default)
            self.assertTrue(hub.submit('/art status'))
            self.assertIn('built-in', str(hub.system_lines))

    def test_art_command_explains_unavailable_plain_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Hub(Path(directory), plain=True)
            self.assertFalse(hub.submit('/art crystal example.json'))
            self.assertIn('unavailable', hub.notice)
