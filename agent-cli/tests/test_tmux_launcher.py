"""Check launcher argument handling without pretending to run tmux."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
GIT_BASH = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git" / "bin" / "bash.exe"
BASH = str(GIT_BASH) if os.name == "nt" and GIT_BASH.is_file() else shutil.which("bash")


@unittest.skipUnless(BASH, "Bash is unavailable")
class TmuxLauncherTests(unittest.TestCase):
    def test_session_creation_and_existing_session_are_distinct(self):
        with tempfile.TemporaryDirectory(prefix="cofai tmux test ") as directory:
            fixture = Path(directory)
            launcher = fixture / 'scripts' / 'cof-ai-tmux.sh'
            launcher.parent.mkdir()
            shutil.copyfile(ROOT / 'scripts' / 'cof-ai-tmux.sh', launcher)
            tmux = fixture / "tmux"
            tmux.write_text(
                "#!/usr/bin/env bash\n"
                "if [ \"$3\" = has-session ]; then [ \"${COFAI_TEST_EXISTS:-0}\" = 1 ]; exit $?; fi\n"
                "printf 'tmux-arg:<%s>\\n' \"$@\"\n",
                encoding="utf-8",
            )
            winpty = fixture / "winpty"
            winpty.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
            cygpath = fixture / "cygpath"
            cygpath.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
            for path in (tmux, winpty, cygpath):
                path.chmod(0o755)
            environment = os.environ.copy()
            environment["PATH"] = str(fixture) + os.pathsep + environment.get("PATH", "")
            command = [BASH, str(launcher), "test-session"]
            created = subprocess.run(command, cwd=ROOT, env=environment, text=True, capture_output=True, timeout=10)
            self.assertEqual(created.returncode, 0, created.stderr)
            self.assertIn("tmux-arg:<new-session>", created.stdout)
            self.assertIn("tmux-arg:<test-session>", created.stdout)
            self.assertIn("tmux-arg:<--inside>", created.stdout)
            self.assertIn("Launch requested", created.stdout)
            environment["COFAI_TEST_EXISTS"] = "1"
            existing = subprocess.run(command, cwd=ROOT, env=environment, text=True, capture_output=True, timeout=10)
            self.assertEqual(existing.returncode, 0, existing.stderr)
            self.assertIn("already exists", existing.stdout)
            self.assertNotIn("new-session", existing.stdout)
            attached = subprocess.run([BASH, str(launcher), "--attach", "test-session"],
                                      cwd=ROOT, env=environment, text=True, capture_output=True, timeout=10)
            self.assertEqual(attached.returncode, 0, attached.stderr)
            self.assertIn("tmux-arg:<attach-session>", attached.stdout)
            self.assertIn("tmux-arg:<=test-session>", attached.stdout)

    def test_invalid_session_name_is_rejected_before_launch(self):
        result = subprocess.run([BASH, "scripts/cof-ai-tmux.sh", "bad name"], cwd=ROOT,
                                text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 2)
        self.assertIn("Session name", result.stderr)

    def test_inside_uses_project_venv_and_falls_back_to_path(self):
        with tempfile.TemporaryDirectory(prefix="cofai tmux inside ") as directory:
            root = Path(directory)
            script = root / "scripts" / "cof-ai-tmux.sh"
            script.parent.mkdir()
            # Inspect the final argv without launching real winpty against a pipe.
            source = (ROOT / "scripts" / "cof-ai-tmux.sh").read_text(encoding="utf-8")
            self.assertIn('exec winpty "$python"', source)
            source = source.replace('exec winpty "$(cygpath -w "$installed_python")"',
                                    'printf \'arg:<%s>\\n\' "$(cygpath -w "$installed_python")"')
            source = source.replace('"$(cygpath -w "$PWD")"\n    fi',
                                    '"$(cygpath -w "$PWD")"\n        exit 0\n    fi')
            script.write_text(source.replace('exec winpty "$python"',
                                             'printf \'arg:<%s>\\n\' "$python"').replace(
                                                 '"$(cygpath -w "$PWD")"\nfi',
                                                 '"$(cygpath -w "$PWD")"\n    exit 0\nfi'), encoding="utf-8")
            tools = root / "fixture tools"
            tools.mkdir()
            winpty = tools / "winpty"
            winpty.write_text("#!/usr/bin/env bash\nprintf 'arg:<%s>\\n' \"$@\"\n", encoding="utf-8")
            cygpath = tools / "cygpath"
            cygpath.write_text("#!/usr/bin/env bash\nprintf '%s' \"$2\"\n", encoding="utf-8")
            for path in (winpty, cygpath):
                path.chmod(0o755)
            environment = {**os.environ, "PATH": str(tools) + os.pathsep + os.environ.get("PATH", "")}
            command = [BASH, str(script), "--inside", str(root)]
            fallback = subprocess.run(command, cwd=root, env=environment, text=True, capture_output=True, timeout=10)
            self.assertEqual(fallback.returncode, 0, fallback.stderr)
            self.assertIn("arg:<python>", fallback.stdout)
            venv_python = root / ".venv" / "Scripts" / "python.exe"
            venv_python.parent.mkdir(parents=True)
            venv_python.touch()
            venv = subprocess.run(command, cwd=root, env=environment, text=True, capture_output=True, timeout=10)
            self.assertEqual(venv.returncode, 0, venv.stderr)
            self.assertIn("/.venv/Scripts/python.exe>", venv.stdout.replace("\\", "/"))
            self.assertIn("arg:<--workspace>", venv.stdout)
            environment['COFAI_TMUX_INSTALLED_PYTHON'] = venv_python.as_posix()
            installed = subprocess.run(command, cwd=root, env=environment, text=True, capture_output=True, timeout=10)
            self.assertEqual(installed.returncode, 0, installed.stderr)
            self.assertIn('arg:<-I>', installed.stdout)
            self.assertIn('arg:<companion_cli.hub.terminal>', installed.stdout)
            environment['COFAI_TMUX_INSTALLED_PYTHON'] = (root / 'missing python.exe').as_posix()
            missing = subprocess.run(command, cwd=root, env=environment, text=True, capture_output=True, timeout=10)
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn('Installed Python executable not found', missing.stderr)
            self.assertNotIn('arg:<python>', missing.stdout)


if __name__ == "__main__":
    unittest.main()
