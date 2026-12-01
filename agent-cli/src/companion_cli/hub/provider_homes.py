"""Explicit per-provider configuration directories, applied only to children."""
from __future__ import annotations

import json
import os
from pathlib import Path

from companion_cli.storage.store import CompanionError, app_data_root, json_storage_size, write_json
from .providers import Provider
from .session_store import _workspace_write_lock

_MAX_BYTES = 128_000
_MAX_PROVIDERS = 100


def homes_path() -> Path:
    return app_data_root() / "hub" / "provider-homes-v1.json"


def _name(value: object) -> str:
    if (not isinstance(value, str) or not value or len(value) > 40
            or not all(c.isascii() and (c.isalnum() or c in "-_") for c in value)):
        raise ValueError("Invalid provider name")
    return value.casefold()


def _directory(value: object, *, require_exists: bool) -> str:
    if not isinstance(value, str) or not value or len(value) > 4096 or "\x00" in value:
        raise ValueError("Provider home must be an absolute directory path")
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise ValueError("Provider home must be an absolute directory path")
    if require_exists and not path.is_dir():
        raise ValueError("Provider home directory does not exist")
    return str(path.resolve())


def load_provider_homes() -> dict[str, str]:
    path = homes_path()
    if path.is_symlink():
        raise CompanionError("Refusing to read a symbolic-link provider home store")
    try:
        with path.open("rb") as stream:
            raw = stream.read(_MAX_BYTES + 1)
    except FileNotFoundError:
        return {}
    except OSError as error:
        raise CompanionError("Cannot read provider home settings") from error
    if len(raw) > _MAX_BYTES:
        raise CompanionError("Provider home settings exceed the size limit")
    try:
        payload = json.loads(raw.decode("utf-8"))
        if (not isinstance(payload, dict) or set(payload) != {"version", "homes"}
                or type(payload["version"]) is not int or payload["version"] != 1
                or not isinstance(payload["homes"], dict) or len(payload["homes"]) > _MAX_PROVIDERS):
            raise ValueError("Invalid provider home settings")
        result = {}
        for name, path_value in payload["homes"].items():
            normalized = _name(name)
            if normalized != name or normalized in result:
                raise ValueError("Invalid provider home name")
            result[normalized] = _directory(path_value, require_exists=False)
        return result
    except (UnicodeError, json.JSONDecodeError, ValueError, OSError) as error:
        raise CompanionError("Invalid provider home settings; nothing was loaded") from error


def set_provider_home(name: str, directory: str | None) -> None:
    name = _name(name)
    value = _directory(directory, require_exists=True) if directory is not None else None
    path = homes_path()
    with _workspace_write_lock(path.with_suffix(".lock"), label="provider home settings"):
        homes = load_provider_homes()
        if value is None:
            homes.pop(name, None)
        else:
            if name not in homes and len(homes) >= _MAX_PROVIDERS:
                raise CompanionError("Provider home limit reached")
            homes[name] = value
        document = {"version": 1, "homes": homes}
        if json_storage_size(document) > _MAX_BYTES:
            raise CompanionError("Provider home settings exceed the size limit")
        write_json(path, document)


def provider_home_environment(provider: Provider, directory: str | None) -> dict[str, str]:
    """Build the documented child-only setting for a selected provider."""
    if directory is None:
        return {}
    value = _directory(directory, require_exists=True)
    if provider.protocol == "codex":
        return {"CODEX_HOME": value}
    if provider.protocol == "claude":
        return {"CLAUDE_CONFIG_DIR": value}
    if provider.builtin_kiro:
        return {"KIRO_HOME": value}
    result = {"HOME": value}
    if os.name == "nt":
        path = Path(value)
        result.update({"USERPROFILE": value, "HOMEDRIVE": path.drive,
                       "HOMEPATH": value[len(path.drive):]})
    return result


def provider_home_description(provider: Provider) -> str:
    if provider.protocol == "codex":
        return "Codex uses this as its configuration directory (normally the existing .codex directory)."
    if provider.protocol == "claude":
        return "Claude uses this as its configuration directory."
    if provider.builtin_kiro:
        return "Kiro receives this as KIRO_HOME; some Windows profile restrictions may still prevent startup."
    return "This ACP process receives the directory as HOME and, on Windows, USERPROFILE and home-drive variables; it may use other mechanisms."
