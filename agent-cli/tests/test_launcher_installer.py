"""Exercise installed Windows launchers without changing the user's PATH."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(os.name == "nt" and shutil.which("powershell"), "Windows PowerShell required")
class LauncherInstallerTests(unittest.TestCase):
    def test_installed_launcher_preserves_project_and_workspace_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            workspace = base / "workspace with spaces!"
            workspace.mkdir()
            for name in ("ordinary path", "caf\u00e9", "percent%path", "exclamation!path"):
                with self.subTest(name=name):
                    project = base / name
                    scripts = project / "scripts"
                    scripts.mkdir(parents=True)
                    installer = scripts / "install-cof-ai-command.ps1"
                    shutil.copyfile(ROOT / "scripts" / installer.name, installer)
                    shutil.copyfile(ROOT / "cof-ai.cmd", project / "cof-ai.cmd")
                    for module in (project / "agent-cli/src/companion_cli/hub/terminal.py",
                                   project / "game/custom_engine/main.py"):
                        module.parent.mkdir(parents=True, exist_ok=True)
                        package_root = (project / "agent-cli/src" if module.name == "terminal.py" else project)
                        package = module.parent
                        while package != package_root:
                            (package / "__init__.py").touch()
                            package = package.parent
                        module.write_text(
                            "import json, os, sys\n"
                            "with open(os.environ['COFAI_TEST_RESULT'], 'w', encoding='utf-8') as f:\n"
                            "    json.dump({'args': sys.argv[1:], 'cwd': os.getcwd(), 'module': __file__}, f)\n"
                            "sys.exit(int(os.environ.get('COFAI_TEST_EXIT', '0')))\n",
                            encoding="utf-8",
                        )
                    profile = base / ("profile-" + name)
                    result_file = base / "result.json"
                    env = os.environ.copy()
                    env.update(LOCALAPPDATA=str(profile), COFAI_TEST_RESULT=str(result_file))
                    install = subprocess.run(
                        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                         "-File", str(installer), "-SkipPathUpdate"],
                        env=env, capture_output=True, text=True, timeout=20,
                    )
                    self.assertEqual(install.returncode, 0, install.stderr)
                    shim = profile / "CofAi/bin/cof-ai.cmd"
                    for arguments in ([], ["--game"], [str(workspace)], ['--workspace', str(workspace)],
                                      ['--game', '--workspace', str(workspace)]):
                        with self.subTest(arguments=arguments):
                            result_file.unlink(missing_ok=True)
                            run = subprocess.run([str(shim), *arguments], cwd=workspace, env=env,
                                                 capture_output=True, text=True, timeout=20)
                            self.assertEqual(run.returncode, 0, run.stderr)
                            result = json.loads(result_file.read_text(encoding="utf-8"))
                            self.assertEqual(result["args"], ["--workspace", str(workspace)])
                            self.assertEqual(Path(result["cwd"]), project)
                            self.assertEqual(Path(result["module"]).name,
                                             "main.py" if '--game' in arguments else "terminal.py")
                    env["COFAI_TEST_EXIT"] = "7"
                    run = subprocess.run([str(shim)], cwd=workspace, env=env,
                                         capture_output=True, text=True, timeout=20)
                    self.assertEqual(run.returncode, 7, run.stderr)
                    env["COFAI_TEST_EXIT"] = "0"
                    result_file.unlink(missing_ok=True)
                    # A caller can have delayed expansion enabled even when the
                    # project and installed profile paths contain exclamation marks.
                    run = subprocess.run(["cmd.exe", "/d", "/v:on", "/c", str(shim)],
                                         cwd=workspace, env=env, capture_output=True, text=True, timeout=20)
                    self.assertEqual(run.returncode, 0, run.stderr)
                    result = json.loads(result_file.read_text(encoding="utf-8"))
                    self.assertEqual(result["args"], ["--workspace", str(workspace)])
                    self.assertEqual(Path(result["cwd"]), project)


if __name__ == "__main__":
    unittest.main()
