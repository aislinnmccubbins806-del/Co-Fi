import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from game.custom_engine import main as engine


class GameArgumentsTests(unittest.TestCase):
    def check_exit(self, arguments, code, expected):
        output = io.StringIO()
        with patch('sys.argv', ['cof-ai-game', *arguments]), patch.object(engine, 'CofAiGame') as game, \
             contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            with self.assertRaises(SystemExit) as stopped:
                engine.main()
            self.assertEqual(stopped.exception.code, code)
            game.assert_not_called()
        self.assertIn(expected, output.getvalue())

    def test_help_and_unknown_flags_never_create_a_window(self):
        self.check_exit(['--help'], 0, '--workspace')
        self.check_exit(['--not-a-real-option'], 2, 'unrecognized arguments')
        self.check_exit(['--workspace'], 2, 'expected one argument')

    def test_missing_path_or_file_rejected_before_game_creation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            file = root / 'file.txt'
            file.write_text('fixture', encoding='utf-8')
            for path in (root / 'missing', file):
                self.check_exit(['--workspace', str(path)], 2, 'existing directory')

    def test_valid_workspace_is_resolved_before_launch(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(engine, 'CofAiGame') as game:
            with patch('sys.argv', ['cof-ai-game', '--workspace', directory]):
                engine.main()
            game.assert_called_once_with(Path(directory).resolve())
            game.return_value.root.mainloop.assert_called_once()

    def test_missing_tk_gives_actionable_error(self):
        output = io.StringIO()
        with patch('sys.argv', ['cof-ai-game']), contextlib.redirect_stderr(output), \
             patch.object(engine, 'CofAiGame', side_effect=ModuleNotFoundError('No Tk', name='_tkinter')):
            with self.assertRaises(SystemExit) as stopped:
                engine.main()
            self.assertEqual(stopped.exception.code, 1)
        self.assertIn('requires Python with Tk support', output.getvalue())
