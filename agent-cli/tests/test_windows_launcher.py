"""Exercise the Windows launcher without starting an interactive session."""
import os
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(os.name == 'nt', 'Windows batch launcher')
class WindowsLauncherTests(unittest.TestCase):
    def test_help_and_invalid_arguments_do_not_start_python(self):
        with tempfile.TemporaryDirectory() as directory:
            launcher = Path(directory) / 'cof-ai.cmd'
            shutil.copyfile(ROOT / 'cof-ai.cmd', launcher)
            env = {**os.environ, 'PATH': ''}
            for arguments in (['--help'], ['-h'], ['/?'], ['--workspace'], ['--unknown'],
                              ['--game', '--game'], ['one', 'two'], ['--workspace', '--game']):
                with self.subTest(arguments=arguments):
                    result = subprocess.run([str(launcher), *arguments], cwd=directory, env=env,
                                            capture_output=True, text=True, timeout=10)
                    help_requested = arguments[0] in {'--help', '-h', '/?'}
                    self.assertEqual(result.returncode, 0 if help_requested else 2, result.stderr)
                    self.assertIn('Usage:' if help_requested else 'Invalid Cof-Ai', result.stdout if help_requested else result.stderr)

    def test_explicit_and_relative_workspace_are_resolved_from_caller(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            project = base / 'installation'
            module = project / 'agent-cli/src/companion_cli/hub'
            module.mkdir(parents=True)
            shutil.copyfile(ROOT / 'cof-ai.cmd', project / 'cof-ai.cmd')
            (module / 'terminal.py').write_text('import sys,json\nprint(json.dumps(sys.argv[1:]))\n', encoding='utf-8')
            game = project / 'game/custom_engine'
            game.mkdir(parents=True)
            (game / 'main.py').write_text('import sys,json\nprint(json.dumps(sys.argv[1:]))\n', encoding='utf-8')
            workspace = base / 'caller' / 'project space!'
            workspace.mkdir(parents=True)
            env = {**os.environ, 'PATH': str(Path(sys.executable).parent), 'PYTHONPATH': ''}
            for arguments in (['project space!'], ['--workspace', 'project space!'],
                              ['--game', '--workspace', 'project space!'], ['project space!', '--game']):
                with self.subTest(arguments=arguments):
                    result = subprocess.run([str(project / 'cof-ai.cmd'), *arguments], cwd=workspace.parent,
                                            env=env, capture_output=True, text=True, timeout=10)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(json.loads(result.stdout), ['--workspace', str(workspace)])
            result = subprocess.run([str(project / 'cof-ai.cmd'), '--workspace', 'missing'], cwd=base,
                                    env=env, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 2)
            self.assertIn('existing directory', result.stderr)

    @unittest.skipUnless((ROOT / '.venv/Scripts/python.exe').is_file(), 'Project venv not configured')
    def test_project_venv_launches_without_python_on_path(self):
        with tempfile.TemporaryDirectory() as directory:
            env = {**os.environ, 'PATH': ''}
            result = subprocess.run([os.environ['COMSPEC'], '/d', '/c', str(ROOT / 'cof-ai.cmd')],
                                    cwd=directory, env=env, capture_output=True, text=True, timeout=20)
        # Captured subprocess pipes are intentionally not a Windows console.
        # Reaching the hub's terminal check proves the interpreter launched.
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn('interactive inbox currently requires a Windows terminal', result.stderr)

    def test_falls_back_to_path_python_without_project_venv(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copyfile(ROOT / 'cof-ai.cmd', root / 'cof-ai.cmd')
            module = root / 'agent-cli/src/companion_cli/hub'
            module.mkdir(parents=True)
            (module / 'terminal.py').write_text('import sys\nprint("LAUNCHED", sys.argv[1:])\n', encoding='utf-8')
            env = {**os.environ, 'PATH': str(Path(sys.executable).parent), 'PYTHONPATH': ''}
            result = subprocess.run([os.environ['COMSPEC'], '/d', '/c', str(root / 'cof-ai.cmd')],
                                    cwd=root, env=env, capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('LAUNCHED', result.stdout)
            self.assertIn('--workspace', result.stdout)


if __name__ == '__main__':
    unittest.main()
