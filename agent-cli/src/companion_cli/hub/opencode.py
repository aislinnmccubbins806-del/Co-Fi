"""OpenCode ACP session with coordinated startup inside this hub process."""
import threading

from .kiro import KiroSession

_START_LOCK = threading.Lock()


class OpenCodeSession(KiroSession):
    """Serialize initialization; independent sessions run concurrently once ready.

    OpenCode 2.2.5 on Windows has failed to initialize two fresh-profile ACP
    processes started simultaneously. This lock does not coordinate separate
    Cof-Ai processes or establish compatibility with other OpenCode versions.
    """

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._startup_closed = threading.Event()

    def start(self) -> None:
        while not self._startup_closed.is_set():
            if not _START_LOCK.acquire(timeout=0.1):
                continue
            try:
                if self._startup_closed.is_set():
                    break
                return super().start()
            finally:
                _START_LOCK.release()
        raise RuntimeError("OpenCode session was closed before startup")

    def close(self) -> None:
        self._startup_closed.set()
        super().close()
