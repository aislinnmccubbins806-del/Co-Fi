"""Launch the canonical custom engine from source or its installed package."""
import os
import argparse
import subprocess
import sys
from pathlib import Path

from .runtime_paths import checkout_root


def main():
    root = checkout_root()
    if root is None:
        from .game.main import main as run_game
        run_game()
        return
    environment = os.environ.copy()
    inherited = environment.get('PYTHONPATH')
    environment['PYTHONPATH'] = str(root) + (os.pathsep + inherited if inherited else '')
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument('--workspace', type=Path, default=Path.cwd())
    args, remaining = parser.parse_known_args()
    workspace = args.workspace.expanduser().resolve()
    raise SystemExit(subprocess.call([sys.executable, '-m', 'game.custom_engine.main',
                                     '--workspace', str(workspace), *remaining],
                                    cwd=root, env=environment))
