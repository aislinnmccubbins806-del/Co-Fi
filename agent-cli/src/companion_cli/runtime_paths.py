"""Resolve trusted shipped resources in a source checkout or installed wheel."""
import os
from pathlib import Path


PACKAGE = Path(__file__).resolve().parent


def checkout_root():
    candidate = PACKAGE.parents[2]
    if (candidate / 'agent-cli/src/companion_cli').resolve() == PACKAGE:
        return candidate
    return None


def resource_path(relative):
    root = checkout_root()
    return root / relative if root is not None else PACKAGE / '_resources' / relative


def native_binary(name):
    root = checkout_root()
    directory = root / '.tools/cofai-rust-target/release' if root is not None else PACKAGE / '_native'
    return directory / (name + ('.exe' if os.name == 'nt' else ''))
