from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from companion_cli import game_launcher


class GameLauncherTests(unittest.TestCase):
    def test_relative_workspace_resolves_before_launch_directory_change(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(game_launcher, 'checkout_root', return_value=root), \
                 patch.object(game_launcher.subprocess, 'call', return_value=0) as call, \
                 patch.object(sys, 'argv', ['cof-ai-game', '--workspace', 'relative project', '--smoke-test']):
                with self.assertRaises(SystemExit) as stopped:
                    game_launcher.main()
                self.assertEqual(stopped.exception.code, 0)
                argv = call.call_args.args[0]
                self.assertEqual(argv[argv.index('--workspace') + 1], str((Path.cwd() / 'relative project').resolve()))
                self.assertEqual(call.call_args.kwargs['cwd'], root)
                self.assertIn('--smoke-test', argv)

    def test_help_is_forwarded_and_child_exit_status_preserved(self):
        with patch.object(game_launcher, 'checkout_root', return_value=Path.cwd()), \
             patch.object(game_launcher.subprocess, 'call', return_value=2) as call, \
             patch.object(sys, 'argv', ['cof-ai-game', '--help']):
            with self.assertRaises(SystemExit) as stopped:
                game_launcher.main()
            self.assertEqual(stopped.exception.code, 2)
            self.assertIn('--help', call.call_args.args[0])
