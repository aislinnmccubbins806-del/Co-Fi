"""OpenCode startup coordination does not keep a closed session queued."""
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from companion_cli.hub.kiro import KiroSession
from companion_cli.hub.opencode import OpenCodeSession, _START_LOCK


class OpenCodeSessionTests(unittest.TestCase):
    def test_closed_queued_session_never_starts_provider(self):
        with tempfile.TemporaryDirectory() as directory:
            session = OpenCodeSession(sys.executable, Path(directory), launch_args=("acp",))
            errors = []
            def start():
                try:
                    session.start()
                except RuntimeError as error:
                    errors.append(str(error))
            with patch.object(KiroSession, "start") as actual_start, _START_LOCK:
                worker = threading.Thread(target=start)
                worker.start()
                session.close()
                worker.join(timeout=2)
                self.assertFalse(worker.is_alive())
                actual_start.assert_not_called()
            self.assertEqual(errors, ["OpenCode session was closed before startup"])


if __name__ == "__main__":
    unittest.main()
