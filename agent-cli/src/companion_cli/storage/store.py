"""Per-user local state storage, isolated by canonical workspace path."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import tempfile
from pathlib import Path
from typing import Any


class CompanionError(Exception):
    """Expected user-facing CLI error."""


def canonical_workspace(raw: str | None) -> Path:
    candidate = Path(raw or os.getcwd()).expanduser()
    try:
        resolved = candidate.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise CompanionError(f"Cannot access workspace: {candidate}") from exc
    if not resolved.is_dir():
        raise CompanionError(f"Workspace is not a directory: {resolved}")
    return resolved


def app_data_root() -> Path:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        if base:
            return Path(base) / "CofAi"
    elif platform.system() == "Darwin":
        return Path.home() / "Library" / "Application Support" / "Cof-Ai"
    base = os.environ.get("XDG_DATA_HOME")
    return (Path(base) if base else Path.home() / ".local" / "share") / "cof-ai"


def workspace_data_dir(workspace: Path) -> Path:
    key = hashlib.sha256(os.path.normcase(str(workspace)).encode("utf-8")).hexdigest()[:24]
    return app_data_root() / "workspaces" / key


def read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        if path.name == "config.json":
            message = "No companion setup was found for this workspace. Run `companion init` first."
        elif path.name == "project-state.json":
            message = "No project sweep is available yet. Run `companion sweep` first."
        elif path.name == "quest.json":
            message = "No quest is available yet. Run `companion next-quest` first."
        else:
            message = f"Companion state is missing: {path.name}"
        raise CompanionError(message) from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise CompanionError(f"Cannot read companion state: {path.name}") from exc
    if not isinstance(value, dict):
        raise CompanionError(f"Invalid companion state object: {path.name}")
    return value


def _json_payload(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def json_storage_size(value: dict[str, Any]) -> int:
    """Count UTF-8 bytes after the text writer's platform newline conversion."""
    return len(_json_payload(value).replace("\n", os.linesep).encode("utf-8"))


def write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise CompanionError(f"Refusing to replace a symbolic link: {path}")
    payload = _json_payload(value)
    temp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as stream:
            temp_name = stream.name
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, path)
    except OSError as exc:
        if temp_name:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
        raise CompanionError(f"Cannot save companion state: {path.name}") from exc

