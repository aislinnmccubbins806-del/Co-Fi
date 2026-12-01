"""Local provider registry: explicit executable paths and supported protocols."""
from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from companion_cli.runtime_paths import native_binary, checkout_root
from companion_cli.storage.store import app_data_root, json_storage_size, write_json
from .session_store import _workspace_write_lock

KIRO_DEFAULT_ARGS = ("acp", "--agent-engine", "v1")
_MAX_REGISTRY_BYTES = 128_000
_MAX_REGISTERED_PROVIDERS = 100


@dataclass(frozen=True)
class Provider:
    name: str
    executable: str
    protocol: str
    args: tuple[str, ...] = ()
    builtin_kiro: bool = False
    builtin_opencode: bool = False


def registry_path() -> Path:
    return app_data_root() / "hub" / "providers.json"


def find_claude_executable() -> str | None:
    found = shutil.which("claude")
    if found and Path(found).suffix.lower() not in (".bat", ".cmd"):
        return found
    profile = os.environ.get("USERPROFILE") if os.name == "nt" else None
    if profile:
        candidate = Path(profile) / ".local" / "bin" / "claude.exe"
        if candidate.is_file():
            return str(candidate)
    return found


def find_opencode_executable() -> str | None:
    """Find a native OpenCode CLI without accepting a Windows batch shim."""
    found = shutil.which("opencode")
    if found and Path(found).suffix.lower() not in (".bat", ".cmd"):
        return found
    executable = "opencode.exe" if os.name == "nt" else "opencode"
    root = checkout_root()
    candidates = [root / ".tools" / "opencode-home" / ".opencode" / "bin" / executable] if root else []
    profile = os.environ.get("USERPROFILE") if os.name == "nt" else os.environ.get("HOME")
    if profile:
        candidates.append(Path(profile) / ".opencode" / "bin" / executable)
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    # Preserve a discovered batch shim so the existing unsupported-launcher
    # diagnostic remains visible rather than claiming the CLI is absent.
    return found


def load_providers() -> dict[str, Provider]:
    providers: dict[str, Provider] = {}
    for name, command, protocol in (("codex", "codex", "codex"), ("kiro", "kiro-cli", "acp")):
        executable = shutil.which(command)
        if executable:
            providers[name] = Provider(name, executable, protocol, KIRO_DEFAULT_ARGS if name == "kiro" else (), name == "kiro")
    claude = find_claude_executable()
    if claude:
        providers["claude"] = Provider("claude", claude, "claude")
    opencode = find_opencode_executable()
    if opencode:
        providers["opencode"] = Provider("opencode", opencode, "acp", ("acp",), builtin_opencode=True)
    for provider in _registered(registry_path()):
        providers[provider.name] = provider
    from .api_workflows import load_workflows
    backend = native_binary('cofai-command-core')
    for config in load_workflows().values():
        if config['kind'] == 'chat' and config['name'] not in providers:
            providers[config['name']] = Provider(config['name'], str(backend), 'api')
    return providers


def validate_provider(name: object, executable: object, protocol: object, args: object = (), *, require_exists: bool = True) -> Provider:
    if not isinstance(name, str) or not name or len(name) > 40 or not all(c.isascii() and (c.isalnum() or c in "-_") for c in name):
        raise ValueError("Provider name must contain only letters, numbers, hyphens or underscores")
    if protocol not in ("acp", "codex", "claude"):
        raise ValueError("Supported protocols: acp, codex, claude")
    if (not isinstance(executable, str) or not executable or len(executable) > 4096
            or "\x00" in executable or not Path(executable).is_absolute()):
        raise ValueError("Provider executable must be an absolute file path")
    if require_exists and not Path(executable).is_file():
        raise ValueError("Provider executable was not found; update it with /provider add")
    if Path(executable).suffix.lower() in (".bat", ".cmd"):
        raise ValueError("Batch scripts are not supported as provider executables")
    if not isinstance(args, (list, tuple)) or len(args) > 16 or any(not isinstance(arg, str) or not arg or len(arg) > 512 or "\x00" in arg for arg in args):
        raise ValueError("Provider arguments must be nonempty strings (maximum 16)")
    if protocol != "acp" and args:
        raise ValueError("Custom arguments are supported only for ACP providers")
    return Provider(name.casefold(), str(Path(executable).resolve()), str(protocol), tuple(args))


def save_provider(name: str, executable: str, protocol: str, args: tuple[str, ...] = (), *, replace: bool = False) -> Provider:
    provider = validate_provider(name, executable, protocol, args)
    path = registry_path()
    with _workspace_write_lock(path.with_suffix(".lock"), label="provider configuration"):
        _save_provider_locked(path, provider, replace=replace)
    return provider


def _save_provider_locked(path: Path, provider: Provider, *, replace: bool) -> None:
    existing = _registered(path)
    previous = next((p for p in existing if p.name == provider.name), None)
    if previous is not None and previous != provider and not replace:
        raise ValueError("Provider exists /provider add --replace")
    current = [p for p in existing if p.name != provider.name]
    current.append(provider)
    if len(current) > _MAX_REGISTERED_PROVIDERS:
        raise ValueError("Provider registration limit reached")
    _write_registry(path, current)


def _write_registry(path: Path, providers: list[Provider]) -> None:
    document = {"version": 1, "providers": [{"name": p.name, "executable": p.executable, "protocol": p.protocol, "args": p.args} for p in providers]}
    if json_storage_size(document) > _MAX_REGISTRY_BYTES:
        raise ValueError("Provider configuration exceeds the size limit")
    write_json(path, document)


def _registered(path: Path) -> list[Provider]:
    if path.is_symlink():
        raise ValueError("Refusing to read a symbolic-link provider configuration")
    try:
        with path.open("rb") as stream:
            raw = stream.read(_MAX_REGISTRY_BYTES + 1)
    except FileNotFoundError:
        return []
    except OSError as error:
        raise ValueError("Cannot read provider configuration") from error
    if len(raw) > _MAX_REGISTRY_BYTES:
        raise ValueError("Provider configuration exceeds the size limit")
    try:
        payload = json.loads(raw.decode("utf-8"))
        if (not isinstance(payload, dict) or type(payload.get("version")) is not int or payload["version"] != 1
                or not isinstance(payload.get("providers"), list) or len(payload["providers"]) > _MAX_REGISTERED_PROVIDERS):
            raise ValueError("Invalid provider configuration")
        current, names = [], set()
        for item in payload["providers"]:
            if not isinstance(item, dict):
                raise ValueError("Invalid provider entry")
            provider = validate_provider(item.get("name"), item.get("executable"), item.get("protocol"), item.get("args", []), require_exists=False)
            if provider.name in names:
                raise ValueError("Duplicate provider name in configuration")
            names.add(provider.name)
            current.append(provider)
        return current
    except (UnicodeError, json.JSONDecodeError, OSError) as error:
        raise ValueError("Cannot read provider configuration") from error


def remove_provider(name: str) -> bool:
    """Remove an explicit registration, never the executable or auto-discovery."""
    if not isinstance(name, str) or not name or len(name) > 40 or not all(c.isascii() and (c.isalnum() or c in "-_") for c in name):
        raise ValueError("Invalid provider name")
    path = registry_path()
    with _workspace_write_lock(path.with_suffix(".lock"), label="provider configuration"):
        current = _registered(path)
        kept = [p for p in current if p.name != name.casefold()]
        if len(kept) == len(current):
            return False
        _write_registry(path, kept)
    return True
