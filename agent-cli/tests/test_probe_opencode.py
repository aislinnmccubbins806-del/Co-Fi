"""Verify the OpenCode probe's real ACP exchange without a provider account."""
import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from companion_cli.hub.providers import Provider

ROOT = Path(__file__).resolve().parents[2]


class OpenCodeProbeTests(unittest.TestCase):
    def test_probe_initializes_and_creates_session_without_prompt(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture, record = root / "agent.py", root / "methods.json"
            fixture.write_text('''import json,sys\nmethods=[]\nfor line in sys.stdin:\n m=json.loads(line); methods.append(m["method"])\n result={"protocolVersion":1,"agentCapabilities":{}} if m["method"]=="initialize" else {"sessionId":"private-session"}\n print(json.dumps({"jsonrpc":"2.0","id":m["id"],"result":result}),flush=True)\nopen(sys.argv[1],"w").write(json.dumps(methods))\n''', encoding="utf-8")
            spec = importlib.util.spec_from_file_location("cofai_opencode_probe", ROOT / "scripts" / "probe-opencode-startup.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            provider = Provider("opencode", sys.executable, "acp", (str(fixture), str(record)))
            output = io.StringIO()
            with patch.object(module, "load_providers", return_value={"opencode": provider}), \
                 patch.object(module, "load_provider_homes", return_value={}), \
                 patch.object(sys, "argv", ["probe", "--timeout", "5"]), contextlib.redirect_stdout(output):
                self.assertEqual(module.main(), 0)
            self.assertEqual(json.loads(record.read_text(encoding="utf-8")), ["initialize", "session/new"])
            self.assertNotIn("private-session", output.getvalue())
            self.assertIn("No model prompt was sent", output.getvalue())


if __name__ == "__main__":
    unittest.main()
