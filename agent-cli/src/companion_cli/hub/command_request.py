"""Validate local command proposals without approving or executing them."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping


@dataclass(frozen=True)
class EnvironmentOverride:
    """An explicit child environment value; representations redact both fields."""
    name: str = field(repr=False)
    value: str = field(repr=False)


def _environment_names_equal(left: str, right: str) -> bool:
    if os.name != 'nt':
        # Rust uses ASCII-only case-insensitive comparison on non-Windows.
        lower = str.maketrans('ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz')
        return left.translate(lower) == right.translate(lower)
    import ctypes
    compare = ctypes.WinDLL('kernel32', use_last_error=True).CompareStringOrdinal
    compare.argtypes = [ctypes.c_wchar_p, ctypes.c_int, ctypes.c_wchar_p, ctypes.c_int, ctypes.c_int]
    compare.restype = ctypes.c_int
    result = compare(left, len(left.encode('utf-16-le')) // 2, right, len(right.encode('utf-16-le')) // 2, 1)
    if result == 0:
        raise ValueError('Environment name comparison failed')
    return result == 2


def _environment(value: object) -> tuple[EnvironmentOverride, ...]:
    if not isinstance(value, list) or len(value) > 128:
        raise ValueError('Invalid environment overrides')
    result: list[EnvironmentOverride] = []
    total_bytes, total_wide = 0, 1
    for item in value:
        if not isinstance(item, dict) or set(item) != {'name', 'value'}:
            raise ValueError('Invalid environment override')
        name, content = item['name'], item['value']
        if (not isinstance(name, str) or not name or len(name) > 256
                or any(char == '=' or ord(char) < 32 or ord(char) == 127 for char in name)
                or not isinstance(content, str) or len(content) > 8192 or '\x00' in content):
            raise ValueError('Invalid environment override')
        try:
            total_bytes += len(name.encode('utf-8')) + len(content.encode('utf-8'))
            total_wide += (len(name.encode('utf-16-le')) + len(content.encode('utf-16-le'))) // 2 + 2
        except UnicodeEncodeError as error:
            raise ValueError('Invalid environment override') from error
        if total_bytes > 65_536 or total_wide > 16_384:
            raise ValueError('Environment overrides exceed size limits')
        if any(_environment_names_equal(name, previous.name) for previous in result):
            raise ValueError('Duplicate environment name')
        result.append(EnvironmentOverride(name, content))
    return tuple(result)


@dataclass(frozen=True)
class CommandRequest:
    """An immutable, workspace-scoped proposal; not a permission grant."""

    argv: tuple[str, ...]
    cwd: Path
    timeout_ms: int
    output_limit_bytes: int
    env: tuple[EnvironmentOverride, ...] = ()
    version: int = 1

    @classmethod
    def from_document(cls, document: Mapping[str, Any], workspace: Path) -> "CommandRequest":
        if not isinstance(document, dict):
            raise ValueError("Invalid command proposal fields")
        version = document.get('version')
        if type(version) is not int or version not in (1, 2):
            raise ValueError("Unsupported command proposal version")
        fields = {"version", "argv", "cwd", "timeout_ms", "output_limit_bytes"}
        if set(document) != (fields | ({'env'} if version == 2 else set())):
            raise ValueError("Invalid command proposal fields")
        env = _environment(document['env']) if version == 2 else ()
        argv = document["argv"]
        if (not isinstance(argv, list) or not 1 <= len(argv) <= 128
                or any(not isinstance(arg, str) or len(arg) > 8192 or "\x00" in arg for arg in argv)
                or not argv[0]):
            raise ValueError("Invalid command arguments")
        cwd_value = document["cwd"]
        if not isinstance(cwd_value, str) or not 1 <= len(cwd_value) <= 4096 or "\x00" in cwd_value:
            raise ValueError("Invalid command working directory")
        try:
            for item in [*argv, cwd_value]:
                item.encode('utf-8')
        except UnicodeEncodeError as error:
            raise ValueError('Invalid Unicode in command proposal') from error
        timeout = document["timeout_ms"]
        output_limit = document["output_limit_bytes"]
        if type(timeout) is not int or not 1000 <= timeout <= 3_600_000:
            raise ValueError("Invalid command timeout")
        if type(output_limit) is not int or not 1024 <= output_limit <= 1_048_576:
            raise ValueError("Invalid command output limit")
        try:
            root = Path(workspace).resolve(strict=True)
            requested = Path(cwd_value)
            cwd = (requested if requested.is_absolute() else root / requested).resolve(strict=True)
        except (OSError, RuntimeError) as error:
            raise ValueError("Command working directory does not exist or cannot be resolved") from error
        if not root.is_dir() or not cwd.is_dir() or not cwd.is_relative_to(root):
            raise ValueError("Command working directory must be inside the workspace")
        return cls(tuple(argv), cwd, timeout, output_limit, env, version)
