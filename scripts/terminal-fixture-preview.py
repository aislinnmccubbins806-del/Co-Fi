"""Interactive Cof-Ai preview using isolated, credential-free ACP fixtures.

This is a developer test, not a provider. It creates no real model sessions.
Run in a Windows terminal; start sessions with /agent new fixture NAME. An
explicit --workspace changes the working directory for any user-run command;
such commands keep the permissions of the invoking user.
"""
from __future__ import annotations

import os
import argparse
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'agent-cli' / 'src'))
from companion_cli.hub import terminal
from companion_cli.hub.providers import Provider

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', type=Path, help='existing workspace to use instead of the temporary one')
    args = parser.parse_args()
    workspace = args.workspace.resolve(strict=True) if args.workspace is not None else None
    if workspace is not None and not workspace.is_dir():
        parser.error('--workspace must be a directory')
    with tempfile.TemporaryDirectory(prefix='cofai-ui-fixture-') as directory:
        root = Path(directory)
        # Provider registrations and session metadata remain inside the
        # temporary directory. No real providers or credentials are loaded.
        profile = root / 'profile'
        profile.mkdir()
        fixture_path = ROOT / 'scripts' / 'fixtures' / 'acp_terminal_preview.py'
        fixture = Provider('fixture', sys.executable, 'acp', ('-u', str(fixture_path)))
        with patch.dict(os.environ, {'LOCALAPPDATA': str(profile), 'XDG_DATA_HOME': str(profile)}), \
             patch('companion_cli.hub.terminal.load_providers', return_value={'fixture': fixture}), \
             patch('companion_cli.hub.terminal.load_provider_homes', return_value={}):
            sys.argv = [sys.argv[0], '--workspace', str(workspace or root)]
            terminal.main()


if __name__ == '__main__':
    main()
