import base64
import json
import subprocess
import tempfile
import unittest
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from unittest.mock import patch
from companion_cli.hub.image_input import command, ImagePrompt

ROOT = Path(__file__).resolve().parents[2]
EXE = ROOT / '.tools/cofai-rust-target/release/cofai-image.exe'
PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=')


@unittest.skipUnless(EXE.is_file(), 'Build Rust image packager first')
class ImageTests(unittest.TestCase):
    def test_local_browser_lists_valid_and_rejected_images_without_sending(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.tools') as folder:
            root = Path(folder)
            (root / 'good preview.PNG').write_bytes(PNG)
            (root / 'broken.jpg').write_bytes(b'not an image')
            (root / 'large.png').write_bytes(PNG + bytes(409600))
            (root / 'private.txt').write_text('not image input')
            (root / 'nested').mkdir()
            (root / 'nested' / 'hidden.png').write_bytes(PNG)
            adapter = SimpleNamespace(workspace=root, supports_image_input=lambda: False)
            manager = Mock(sessions={'artist': SimpleNamespace(adapter=adapter, status='running', busy=True)})
            hub = SimpleNamespace(active=lambda: 'artist', manager=manager, lines={'artist': deque()},
                                  _scroll_to_entry_start=Mock(),
                                  _command_backend_executable=EXE.with_name('cofai-command-core.exe'),
                                  _finish_submission=Mock())
            command(hub, ('--list',))
            rendered = '\n'.join(hub.lines['artist'])
            self.assertIn('good preview.PNG | image/png | 1x1', rendered)
            self.assertIn('broken.jpg | Unavailable', rendered)
            self.assertIn('exceeds 400 KiB', rendered)
            self.assertNotIn('private.txt', rendered)
            self.assertNotIn('hidden.png', rendered)
            self.assertNotIn(base64.b64encode(PNG).decode(), rendered)
            command(hub, ('--list', 'nested'))
            self.assertIn('hidden.png', '\n'.join(hub.lines['artist']))
            with self.assertRaisesRegex(ValueError, 'inside the selected workspace'):
                command(hub, ('--list', str(ROOT)))
            with self.assertRaisesRegex(ValueError, 'Use /image --list'):
                command(hub, ('--list', '.', 'extra'))
            manager.send.assert_not_called()
            hub._finish_submission.assert_not_called()

    def test_native_browser_is_bounded_and_returns_no_binary(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.tools') as folder:
            root = Path(folder)
            for index in range(55):
                (root / f'{index:02}.png').write_bytes(PNG)
            result = subprocess.run([str(EXE), '--list', str(root), '.'], capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            value = json.loads(result.stdout)
            self.assertEqual(len(value['images']), 50)
            self.assertTrue(value['truncated'])
            self.assertFalse(value['recursive'])
            self.assertTrue(all('data' not in item for item in value['images']))
            paths = [item['path'] for item in value['images']]
            self.assertEqual(paths, sorted(paths))

    def test_local_inspection_never_sends_even_for_busy_text_only_session(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.tools') as folder:
            root = Path(folder)
            (root / 'preview.png').write_bytes(PNG)
            adapter = SimpleNamespace(workspace=root, supports_image_input=lambda: False)
            manager = Mock(sessions={'artist': SimpleNamespace(adapter=adapter, status='running', busy=True)})
            hub = SimpleNamespace(active=lambda: 'artist', manager=manager,
                                  _command_backend_executable=EXE.with_name('cofai-command-core.exe'),
                                  _finish_submission=Mock())
            command(hub, ('--inspect', 'preview.png'))
            self.assertIn('image/png | 1x1', hub.notice)
            self.assertIn('No image sent', hub.notice)
            manager.send.assert_not_called()
            hub._finish_submission.assert_not_called()
            result = subprocess.run([str(EXE), '--inspect', str(root), 'preview.png'], capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn('data', json.loads(result.stdout))
            with self.assertRaisesRegex(ValueError, 'inside the selected workspace'):
                command(hub, ('--inspect', str(ROOT / 'README.md')))
            with self.assertRaisesRegex(ValueError, 'Use /image --inspect'):
                command(hub, ('--inspect', 'preview.png', 'extra'))
            manager.send.assert_not_called()

    def test_comparison_preserves_order_and_rejects_entire_invalid_batch(self):
        from companion_cli.hub.codex import CodexSession
        with tempfile.TemporaryDirectory(dir=ROOT / '.tools') as folder:
            root = Path(folder)
            first, second = PNG, PNG + b'fixture'
            (root / 'reference.png').write_bytes(first)
            (root / 'result.png').write_bytes(second)
            adapter = CodexSession('codex', root)
            adapter.thread_id = 'comparison-thread'
            manager = Mock(sessions={'artist': SimpleNamespace(adapter=adapter, status='ready', busy=False)})
            manager.send.side_effect = lambda name, prompt: adapter.prompt(prompt)
            hub = SimpleNamespace(active=lambda: 'artist', manager=manager,
                                  _command_backend_executable=EXE.with_name('cofai-command-core.exe'),
                                  _finish_submission=Mock())
            args = ('--compare', 'reference.png', 'result.png', '--', 'Compare composition')
            with patch.object(adapter.transport, 'request', return_value={}) as request:
                command(hub, args)
                inputs = request.call_args.args[1]['input']
                self.assertEqual(len(inputs), 3)
                for block, data in zip(inputs[1:], (first, second)):
                    self.assertEqual(block['url'], 'data:image/png;base64,' + base64.b64encode(data).decode())
                self.assertNotIn(base64.b64encode(first).decode(), str(hub._finish_submission.call_args))
                request.reset_mock()
                (root / 'result.png').write_bytes(b'bad image')
                with self.assertRaisesRegex(ValueError, 'Expected PNG or JPEG'):
                    command(hub, args)
                request.assert_not_called()
                (root / 'reference.png').write_bytes(PNG + bytes(220000))
                (root / 'result.png').write_bytes(PNG + bytes(220000))
                with self.assertRaisesRegex(ValueError, 'Combined images exceed'):
                    command(hub, args)
                request.assert_not_called()
                with self.assertRaisesRegex(ValueError, 'inside the selected workspace'):
                    command(hub, ('--compare', 'reference.png', str(ROOT / 'README.md'), '--', 'Compare'))
                request.assert_not_called()

    def test_comparison_syntax_rejected_before_packaging(self):
        for args in (('--compare', 'a', 'b'), ('--compare', 'a', '--', 'Question'),
                     ('--compare', 'a', 'b', '--'),
                     ('--compare', 'a', 'b', 'c', 'd', 'e', '--', 'Question')):
            with self.subTest(args=args), patch('companion_cli.hub.image_input.subprocess.run') as run:
                with self.assertRaises(ValueError):
                    command(SimpleNamespace(), args)
                run.assert_not_called()

    def test_codex_command_packages_exact_bytes_into_selected_turn(self):
        from companion_cli.hub.codex import CodexSession
        with tempfile.TemporaryDirectory(dir=ROOT / '.tools') as folder:
            root = Path(folder)
            (root / 'preview.png').write_bytes(PNG)
            adapter = CodexSession('codex', root)
            adapter.thread_id = 'selected-thread'
            manager = Mock(sessions={'artist': SimpleNamespace(adapter=adapter, status='ready', busy=False)})
            manager.send.side_effect = lambda name, prompt: adapter.prompt(prompt)
            hub = SimpleNamespace(active=lambda: 'artist', manager=manager,
                                  _command_backend_executable=EXE.with_name('cofai-command-core.exe'),
                                  _finish_submission=Mock())
            with patch.object(adapter.transport, 'request', return_value={}) as request:
                command(hub, ('preview.png', 'Review', 'composition'))
            method, params = request.call_args.args
            self.assertEqual(method, 'turn/start')
            self.assertEqual(params['threadId'], 'selected-thread')
            self.assertEqual(params['input'][0], {'type': 'text', 'text': 'Review composition'})
            self.assertEqual(params['input'][1], {'type': 'image', 'url': 'data:image/png;base64,' + base64.b64encode(PNG).decode()})
            self.assertNotIn(base64.b64encode(PNG).decode(), str(hub._finish_submission.call_args))
            request.assert_called_once()

    def test_jpeg_bytes_dimensions_and_limits(self):
        # Header-only fixture: packaging deliberately does not claim full decoding.
        jpeg = bytes([255, 216, 255, 194, 0, 11, 8, 0, 24, 0, 32, 1, 1, 17, 0])
        with tempfile.TemporaryDirectory(dir=ROOT / '.tools') as folder:
            root = Path(folder)
            path = root / 'photo with spaces.jpg'
            def run(data):
                path.write_bytes(data)
                return subprocess.run([str(EXE), str(root), str(path)], capture_output=True)
            result = run(jpeg)
            self.assertEqual(result.returncode, 0, result.stderr)
            value = json.loads(result.stdout)
            self.assertEqual(value['mimeType'], 'image/jpeg')
            self.assertEqual((value['width'], value['height']), (32, 24))
            self.assertEqual(base64.b64decode(value['data']), jpeg)
            self.assertNotEqual(run(jpeg[:-1]).returncode, 0)
            self.assertNotEqual(run(jpeg[:9] + bytes([0, 0]) + jpeg[11:]).returncode, 0)
            self.assertNotEqual(run(jpeg + bytes(409600)).returncode, 0)

    def test_image_cannot_bypass_guided_context_or_model_selection(self):
        from companion_cli.hub.agent_setup import AgentSetup
        from companion_cli.hub.manager import Session
        from companion_cli.hub.terminal import Hub
        with tempfile.TemporaryDirectory(dir=ROOT / '.tools') as folder:
            root = Path(folder)
            (root / 'preview.png').write_bytes(PNG)
            hub = Hub(root)
            adapter = SimpleNamespace(workspace=root, supports_image_input=lambda: True, close=lambda: None)
            session = Session('artist', adapter, 'kiro', status='ready')
            hub.manager.sessions['artist'] = session
            hub.lines['artist'] = deque()
            try:
                for stage in ('connecting', 'model', 'configuring', 'work'):
                    setup = AgentSetup(name='artist', stage=stage, context='Reviewed context', session=session)
                    hub._agent_setup = setup
                    with self.subTest(stage=stage), patch.object(hub.manager, 'send') as send:
                        self.assertFalse(hub.submit('/image preview.png Describe this'))
                        self.assertIn('Finish guided setup', hub.notice)
                        self.assertIs(hub._agent_setup, setup)
                        self.assertEqual(setup.context, 'Reviewed context')
                        send.assert_not_called()
                self.assertTrue(hub.submit('/setup cancel'))
                with patch.object(hub.manager, 'send') as send:
                    self.assertTrue(hub.submit('/image preview.png Describe this'), hub.notice)
                    send.assert_called_once()
            finally:
                hub.close()

    def test_hub_command_and_post_send_log_failure_do_not_retry(self):
        from companion_cli.hub.manager import Session
        from companion_cli.hub.terminal import Hub
        with tempfile.TemporaryDirectory(dir=ROOT / '.tools') as folder:
            root = Path(folder)
            (root / 'preview.png').write_bytes(PNG)
            hub = Hub(root)
            adapter = SimpleNamespace(workspace=root, supports_image_input=lambda: True, close=lambda: None)
            hub.manager.sessions['artist'] = Session('artist', adapter, 'kiro', status='ready')
            hub.lines['artist'] = deque()
            try:
                with patch.object(hub.manager, 'send') as send, patch.object(hub, '_log_message', side_effect=OSError('disk failed')):
                    self.assertTrue(hub.submit('/image "preview.png" Describe this'), hub.notice)
                    send.assert_called_once()
                    self.assertIsInstance(send.call_args.args[1], ImagePrompt)
                    self.assertIn('submitted', hub.notice)
            finally:
                hub.close()

    def test_native_packaging_and_rejections(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.tools') as folder:
            root = Path(folder)
            image = root / 'preview.png'
            image.write_bytes(PNG)
            def run(path):
                return subprocess.run([str(EXE), str(root), str(path)], capture_output=True)
            result = run(image)
            self.assertEqual(result.returncode, 0, result.stderr)
            value = json.loads(result.stdout)
            self.assertEqual(base64.b64decode(value['data']), PNG)
            self.assertEqual((value['width'], value['height']), (1, 1))
            self.assertNotEqual(run(ROOT / 'scripts/build-rust-backend.ps1').returncode, 0)
            image.write_bytes(b'not png')
            self.assertNotEqual(run(image).returncode, 0)
            image.write_bytes(PNG + bytes(409601))
            self.assertNotEqual(run(image).returncode, 0)

    def test_selected_recipient_only_and_no_binary_in_log(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.tools') as folder:
            root = Path(folder)
            (root / 'preview.png').write_bytes(PNG)
            adapter = SimpleNamespace(workspace=root, supports_image_input=lambda: True)
            manager = Mock(sessions={'artist': SimpleNamespace(adapter=adapter, status='ready', busy=False)})
            hub = SimpleNamespace(active=lambda: 'artist', manager=manager,
                                  _command_backend_executable=EXE.with_name('cofai-command-core.exe'),
                                  _finish_submission=Mock())
            command(hub, ('preview.png', 'Describe', 'this'))
            manager.send.assert_called_once()
            name, message = manager.send.call_args.args
            self.assertEqual(name, 'artist')
            self.assertIsInstance(message, ImagePrompt)
            self.assertEqual(str(message), 'Describe this')
            self.assertNotIn(message.image['data'], str(hub._finish_submission.call_args))
            manager.send.reset_mock()
            adapter.supports_image_input = lambda: False
            with self.assertRaisesRegex(ValueError, 'does not advertise'):
                command(hub, ('preview.png', 'Describe'))
            manager.send.assert_not_called()
