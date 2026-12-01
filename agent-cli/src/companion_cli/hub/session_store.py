"""Local workspace-scoped provider session metadata, never transcripts."""
from __future__ import annotations

import json
import errno
import os
import re
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from companion_cli.storage.store import CompanionError, json_storage_size, workspace_data_dir, write_json

_MAX_FILE_BYTES = 128_000
_MAX_RECORDS = 100
_PROVIDER = re.compile(r"[a-z0-9_-]{1,40}\Z")
_LOCK_TIMEOUT_SECONDS = 5.0


@contextmanager
def _workspace_write_lock(path: Path, *, label: str = "session metadata"):
    """Serialize cross-process updates without deleting or replacing the lock.

    The persistent lock file is not an ownership marker: the kernel releases
    the lock if a process exits, even if that process crashed. Do not delete it.
    """
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_symlink():
            raise CompanionError(f"Refusing to use a symbolic-link {label} lock")
        flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(path, flags, 0o600)
    except OSError as error:
        raise CompanionError(f"Cannot open hub {label} lock") from error
    acquired = False
    try:
        deadline = time.monotonic() + _LOCK_TIMEOUT_SECONDS
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    os.lseek(descriptor, 0, os.SEEK_SET)
                    msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
                break
            except OSError as error:
                if error.errno not in {errno.EACCES, errno.EAGAIN, errno.EDEADLK} and getattr(error, "winerror", None) not in {33, 36}:
                    raise CompanionError(f"Cannot lock hub {label}") from error
                if time.monotonic() >= deadline:
                    raise CompanionError(f"Hub {label} is busy; try again") from error
                time.sleep(min(0.05, max(0, deadline - time.monotonic())))
        yield
    finally:
        try:
            if acquired:
                if os.name == "nt":
                    import msvcrt
                    os.lseek(descriptor, 0, os.SEEK_SET)
                    msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(descriptor, fcntl.LOCK_UN)
        finally:
            os.close(descriptor)


@dataclass(frozen=True)
class SavedSession:
    name: str
    provider: str
    session_id: str


def validate_session_name(name: object) -> str:
    if (not isinstance(name, str) or not name or name != name.strip()
            or len(name) > 80 or not name.isprintable()):
        raise ValueError("Session name must be 1-80 printable characters without outer whitespace")
    return name


def _validate(name: object, provider: object, session_id: object) -> SavedSession:
    name = validate_session_name(name)
    if not isinstance(provider, str) or not _PROVIDER.fullmatch(provider):
        raise ValueError("Provider must be a lowercase identifier")
    if (not isinstance(session_id, str) or not session_id or session_id != session_id.strip()
            or len(session_id) > 256 or not session_id.isprintable()):
        raise ValueError("Provider session ID must be 1-256 printable characters")
    return SavedSession(name, provider, session_id)


class SessionStore:
    """Save only names, provider names and opaque provider-owned IDs.

    Reading metadata never opens or resumes a provider session. Callers must
    explicitly select a record and invoke the appropriate provider adapter.
    """

    def __init__(self, workspace: Path, *, data_dir: Path | None = None) -> None:
        self.workspace = workspace.resolve(strict=True)
        if not self.workspace.is_dir():
            raise ValueError("Workspace must be a directory")
        self.path = (data_dir if data_dir is not None else workspace_data_dir(self.workspace)) / "hub-sessions-v1.json"
        self.lock_path = self.path.with_suffix(".lock")
        self._lock = threading.RLock()

    def list(self) -> list[SavedSession]:
        with self._lock:
            if self.path.is_symlink():
                raise CompanionError("Refusing to read a symbolic-link session store")
            try:
                with self.path.open("rb") as stream:
                    raw = stream.read(_MAX_FILE_BYTES + 1)
            except FileNotFoundError:
                return []
            except OSError as error:
                raise CompanionError("Cannot read hub session metadata") from error
            if len(raw) > _MAX_FILE_BYTES:
                raise CompanionError("Hub session metadata exceeds size limit")
            try:
                document = json.loads(raw.decode("utf-8"))
                if (not isinstance(document, dict) or set(document) != {"version", "sessions"}
                        or type(document["version"]) is not int or document["version"] != 1
                        or not isinstance(document["sessions"], list)
                        or len(document["sessions"]) > _MAX_RECORDS):
                    raise ValueError("Invalid session metadata document")
                sessions = []
                seen: set[str] = set()
                for record in document["sessions"]:
                    if not isinstance(record, dict) or set(record) != {"name", "provider", "session_id"}:
                        raise ValueError("Invalid session record")
                    session = _validate(record["name"], record["provider"], record["session_id"])
                    if session.name.casefold() in seen:
                        raise ValueError("Duplicate session names")
                    seen.add(session.name.casefold())
                    sessions.append(session)
                return sessions
            except (UnicodeError, json.JSONDecodeError, ValueError, KeyError) as error:
                raise CompanionError("Invalid hub session metadata; no sessions were loaded") from error

    def save(self, name: str, provider: str, session_id: str, *, replace: bool = False) -> SavedSession:
        if type(replace) is not bool:
            raise ValueError("Invalid replacement option")
        record = _validate(name, provider, session_id)
        with self._lock, _workspace_write_lock(self.lock_path):
            records = self.list()
            index = next((i for i, item in enumerate(records) if item.name.casefold() == record.name.casefold()), None)
            if index is None:
                if len(records) >= _MAX_RECORDS:
                    raise CompanionError("Hub session metadata limit reached")
                records.append(record)
            else:
                existing = records[index]
                if not replace and (existing.provider != record.provider or existing.session_id != record.session_id):
                    raise CompanionError("A different saved session already uses this name; use /save-session --replace to replace it")
                records[index] = record
            self._write(records)
        return record

    def remove(self, name: str) -> bool:
        with self._lock, _workspace_write_lock(self.lock_path):
            records = self.list()
            kept = [record for record in records if record.name.casefold() != name.casefold()]
            if len(kept) == len(records):
                return False
            self._write(kept)
            return True

    def _write(self, records: list[SavedSession]) -> None:
        document = {"version": 1, "sessions": [
            {"name": record.name, "provider": record.provider, "session_id": record.session_id}
            for record in records
        ]}
        if json_storage_size(document) > _MAX_FILE_BYTES:
            raise CompanionError("Hub session metadata exceeds size limit; no changes were saved")
        write_json(self.path, document)
