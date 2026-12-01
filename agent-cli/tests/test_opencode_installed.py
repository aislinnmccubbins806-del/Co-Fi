"""Optional real OpenCode ACP startup checks; no model prompt or credentials."""
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from companion_cli.hub.providers import Provider
from companion_cli.hub.terminal import Hub


@unittest.skipUnless(os.environ.get("COFAI_OPENCODE_TEST"), "OpenCode executable not configured")
class InstalledOpenCodeTests(unittest.TestCase):
    def test_concurrent_hub_sessions_start_from_fresh_profile(self):
        executable = Path(os.environ["COFAI_OPENCODE_TEST"]).resolve(strict=True)
        with tempfile.TemporaryDirectory(prefix="cofai-opencode-concurrent-") as directory:
            root = Path(directory)
            profile = root / "profile"
            profile.mkdir()
            environment = {"HOME": str(profile), "USERPROFILE": str(profile),
                           "APPDATA": str(profile / "appdata"), "LOCALAPPDATA": str(profile / "localappdata"),
                           "XDG_CONFIG_HOME": str(profile / "config"), "XDG_DATA_HOME": str(profile / "data"),
                           "XDG_CACHE_HOME": str(profile / "cache")}
            provider = Provider("opencode", str(executable), "acp", ("acp",), builtin_opencode=True)
            with patch.dict(os.environ, environment), \
                 patch("companion_cli.hub.terminal.load_providers", return_value={"opencode": provider}), \
                 patch("companion_cli.hub.terminal.load_provider_homes", return_value={}):
                hub = Hub(root)
                try:
                    self.assertTrue(hub.submit("/agent new opencode one"), hub.notice)
                    self.assertTrue(hub.submit("/agent new opencode two"), hub.notice)
                    deadline = time.monotonic() + 25
                    while time.monotonic() < deadline:
                        hub.poll()
                        states = [hub.manager.sessions[name].status for name in ("one", "two")]
                        if all(state == "ready" for state in states):
                            break
                        if any(state in {"error", "disconnected"} for state in states):
                            self.fail(f"OpenCode concurrent startup failed: {states}; "
                                      f"lines={[list(hub.lines.get(name, ())) for name in ('one', 'two')]}")
                        time.sleep(0.05)
                    self.assertEqual([hub.manager.sessions[name].status for name in ("one", "two")], ["ready", "ready"])
                    self.assertNotEqual(hub.manager.sessions["one"].session_id, hub.manager.sessions["two"].session_id)
                    self.assertEqual(hub.tasks, {})
                finally:
                    hub.close()

    def test_two_isolated_hub_sessions_start_and_close_without_prompt(self):
        executable = Path(os.environ["COFAI_OPENCODE_TEST"]).resolve(strict=True)
        with tempfile.TemporaryDirectory(prefix="cofai-opencode-") as directory:
            root = Path(directory)
            profile = root / "profile"
            profile.mkdir()
            environment = {"HOME": str(profile), "USERPROFILE": str(profile),
                           "APPDATA": str(profile / "appdata"), "LOCALAPPDATA": str(profile / "localappdata"),
                           "XDG_CONFIG_HOME": str(profile / "config"), "XDG_DATA_HOME": str(profile / "data"),
                           "XDG_CACHE_HOME": str(profile / "cache")}
            provider = Provider("opencode", str(executable), "acp", ("acp",), builtin_opencode=True)
            with patch.dict(os.environ, environment), \
                 patch("companion_cli.hub.terminal.load_providers", return_value={"opencode": provider}), \
                 patch("companion_cli.hub.terminal.load_provider_homes", return_value={}):
                hub = Hub(root)
                try:
                    for name in ("one", "two"):
                        self.assertTrue(hub.submit(f"/agent new opencode {name}"), hub.notice)
                        deadline = time.monotonic() + 25
                        while time.monotonic() < deadline:
                            hub.poll()
                            state = hub.manager.sessions[name].status
                            if state == "ready":
                                break
                            if state in {"error", "disconnected"}:
                                self.fail(f"OpenCode startup failed: {state}; {hub.notice}; lines={list(hub.lines[name])}")
                            time.sleep(0.05)
                        self.assertEqual(hub.manager.sessions[name].status, "ready")
                    self.assertEqual([hub.manager.sessions[name].status for name in ("one", "two")], ["ready", "ready"])
                    self.assertNotEqual(hub.manager.sessions["one"].session_id, hub.manager.sessions["two"].session_id)
                    self.assertEqual(hub.tasks, {})
                    self.assertFalse(hub.manager.sessions["one"].busy)
                    self.assertFalse(hub.manager.sessions["two"].busy)
                    # Exercise the public save/close/resume workflow against the
                    # installed provider, preserving its actual session identity.
                    original = hub.manager.sessions['one']
                    original_id = original.session_id
                    self.assertTrue(hub.submit('/agent select one'), hub.notice)
                    self.assertTrue(hub.submit('/save-session'), hub.notice)
                    self.assertTrue(hub.submit('/agent close one'), hub.notice)
                    self.assertNotIn('one', hub.manager.sessions)
                    self.assertTrue(original.closed.is_set())
                    self.assertTrue(hub.submit('/resume one'), hub.notice)
                    restored = hub.manager.sessions['one']
                    deadline = time.monotonic() + 25
                    while time.monotonic() < deadline:
                        hub.poll()
                        if restored.status in {'ready', 'error', 'disconnected'}:
                            break
                        time.sleep(.05)
                    self.assertEqual(restored.status, 'ready', list(hub.lines['one']))
                    self.assertIsNot(restored, original)
                    self.assertEqual(restored.session_id, original_id)
                    self.assertFalse(restored.busy)
                    self.assertEqual(hub.tasks, {})
                finally:
                    hub.close()


if __name__ == "__main__":
    unittest.main()
