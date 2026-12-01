"""Exercise installer fallback and integrity handling without network access."""
import os
import hashlib
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GIT_BASH = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git" / "bin" / "bash.exe"


@unittest.skipUnless(os.name == "nt" and GIT_BASH.is_file() and shutil.which("powershell"),
                     "Windows PowerShell and Git Bash are required")
class TmuxInstallerTests(unittest.TestCase):
    def test_verified_partial_download_is_reused_and_tampering_is_rejected(self):
        with tempfile.TemporaryDirectory(prefix="cofai-tmux-cache-") as directory:
            root = Path(directory)
            scripts = root / "scripts"
            scripts.mkdir()
            installer = scripts / "install-tmux-local.ps1"
            original = (ROOT / "scripts" / "install-tmux-local.ps1").read_text(encoding="utf-8")
            fixture_hash = hashlib.sha256(bytes([1, 2, 3])).hexdigest()
            dependency_hash = hashlib.sha256(bytes([4, 5, 6])).hexdigest()
            installer.write_text(original.replace("8ccd83d29f0f29aa5ed283f00c4770e55731a0f36e488ed05d7a5226034c2560", fixture_hash)
                                 .replace("ce967e0bbeb4cf396a42e6cd7516b6bbcef23237bf0a55099adbdfe1e9b3fce3", dependency_hash), encoding="utf-8")
            (scripts / "cof-ai-tmux.sh").write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
            record = root / "sources.txt"
            wrapper = root / "mock-install.ps1"
            wrapper.write_text(r'''
function global:curl.exe {
    $arguments = @($args)
    $source = $arguments[-1]
    Add-Content -LiteralPath $env:COFAI_TEST_SOURCES -Value $source
    if ($source -like '*tmux-3.8-1*') {
        $position = [Array]::IndexOf($arguments, '--output')
        [IO.File]::WriteAllBytes($arguments[$position + 1], [byte[]](1, 2, 3))
        $global:LASTEXITCODE = 0
    } elseif ($source -like '*libevent*' -and $env:COFAI_TEST_DEPENDENCY -eq 'available') {
        $position = [Array]::IndexOf($arguments, '--output')
        [IO.File]::WriteAllBytes($arguments[$position + 1], [byte[]](4, 5, 6))
        $global:LASTEXITCODE = 0
    } else { $global:LASTEXITCODE = 7 }
}
function global:tar.exe {
    $destination = Join-Path $args[3] ($args[4].Replace('/', '\'))
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $destination) | Out-Null
    [IO.File]::WriteAllBytes($destination, [byte[]](9))
    $global:LASTEXITCODE = 0
}
try { & $env:COFAI_TEST_INSTALLER; exit 0 }
catch { Write-Output $_.Exception.Message; exit 3 }
''', encoding="utf-8")
            env = os.environ.copy()
            env.update(COFAI_TEST_SOURCES=str(record), COFAI_TEST_INSTALLER=str(installer))
            def invoke():
                return subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(wrapper)],
                                      cwd=root, env=env, capture_output=True, text=True, timeout=15)
            first = invoke()
            self.assertEqual(first.returncode, 3, first.stdout + first.stderr)
            cached = root / ".tools" / "cofai-tmux" / "cache" / (fixture_hash + ".pkg.tar.zst")
            self.assertEqual(cached.read_bytes(), bytes([1, 2, 3]))
            first_sources = record.read_text(encoding="utf-8-sig").splitlines()
            self.assertEqual(len(first_sources), 3)
            second = invoke()
            self.assertEqual(second.returncode, 3, second.stdout + second.stderr)
            self.assertIn("Using verified cached tmux", second.stdout)
            second_sources = record.read_text(encoding="utf-8-sig").splitlines()[len(first_sources):]
            self.assertEqual(len(second_sources), 2)
            self.assertTrue(all("libevent" in source for source in second_sources))
            cached.write_bytes(b"tampered")
            third = invoke()
            self.assertEqual(third.returncode, 3, third.stdout + third.stderr)
            self.assertIn("SHA-256 verification failed for cached", third.stdout)
            self.assertEqual(cached.read_bytes(), b"tampered")
            self.assertEqual(len(record.read_text(encoding="utf-8-sig").splitlines()), len(first_sources) + 2)
            self.assertFalse(list((root / ".tools" / "cofai-tmux").glob("staging-*")))
            cached.write_bytes(bytes([1, 2, 3]))
            env["COFAI_TEST_DEPENDENCY"] = "available"
            final = invoke()
            self.assertEqual(final.returncode, 0, final.stdout + final.stderr)
            self.assertEqual((root / ".tools" / "cofai-tmux" / "usr" / "bin" / "tmux.exe").read_bytes(), bytes([9]))
            self.assertEqual((root / ".tools" / "cofai-tmux" / "usr" / "bin" / "msys-event-2-1-7.dll").read_bytes(), bytes([9]))
            binary_dir = root / '.tools' / 'cofai-tmux' / 'usr' / 'bin'
            for component in ('core', 'extra', 'pthreads'):
                self.assertEqual((binary_dir / f'msys-event_{component}-2-1-7.dll').read_bytes(), bytes([9]))
            downloads_before = record.read_bytes()
            missing = binary_dir / 'msys-event_core-2-1-7.dll'
            missing.unlink()
            repaired = invoke()
            self.assertEqual(repaired.returncode, 0, repaired.stdout + repaired.stderr)
            self.assertEqual(missing.read_bytes(), bytes([9]))
            self.assertEqual(record.read_bytes(), downloads_before, 'Repair should use verified cached archives')
            # Fail after adding core: roll back only that new file, preserving
            # both the conflicting file and all prior verified installation files.
            missing.unlink()
            conflicting = binary_dir / 'msys-event_extra-2-1-7.dll'
            conflicting.write_bytes(b'locally-modified')
            refused = invoke()
            self.assertEqual(refused.returncode, 3, refused.stdout + refused.stderr)
            self.assertIn('differs from the verified package', refused.stdout)
            self.assertEqual(conflicting.read_bytes(), b'locally-modified')
            self.assertFalse(missing.exists())
            self.assertEqual((binary_dir / 'tmux.exe').read_bytes(), bytes([9]))
            self.assertEqual(record.read_bytes(), downloads_before)
            self.assertFalse(list((root / '.tools' / 'cofai-tmux').glob('staging-*')))

    def test_failed_mirror_falls_back_but_wrong_hash_is_rejected(self):
        with tempfile.TemporaryDirectory(prefix="cofai-tmux-installer-") as directory:
            root = Path(directory)
            scripts = root / "scripts"
            scripts.mkdir()
            installer = scripts / "install-tmux-local.ps1"
            shutil.copyfile(ROOT / "scripts" / "install-tmux-local.ps1", installer)
            record = root / "sources.txt"
            wrapper = root / "mock-install.ps1"
            wrapper.write_text(r'''
function global:curl.exe {
    $arguments = @($args)
    $source = $arguments[-1]
    Add-Content -LiteralPath $env:COFAI_TEST_SOURCES -Value $source
    if ($source -like 'https://repo.msys2.org/*') {
        $position = [Array]::IndexOf($arguments, '--output')
        [IO.File]::WriteAllBytes($arguments[$position + 1], [byte[]](1, 2, 3))
        $global:LASTEXITCODE = 0
    } else { $global:LASTEXITCODE = 7 }
}
try { & $env:COFAI_TEST_INSTALLER; exit 0 }
catch { Write-Output $_.Exception.Message; exit 3 }
''', encoding="utf-8")
            env = os.environ.copy()
            env["COFAI_TEST_SOURCES"] = str(record)
            env["COFAI_TEST_INSTALLER"] = str(installer)
            result = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(wrapper)],
                                    cwd=root, env=env, capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
            sources = record.read_text(encoding="utf-8-sig").splitlines()
            self.assertEqual(len(sources), 2)
            self.assertTrue(sources[0].startswith("https://mirror.msys2.org/"))
            self.assertTrue(sources[1].startswith("https://repo.msys2.org/"))
            self.assertIn("SHA-256 verification failed", result.stdout)
            self.assertFalse((root / ".tools" / "cofai-tmux" / "usr" / "bin" / "tmux.exe").exists())
            self.assertFalse(list((root / ".tools" / "cofai-tmux").glob("staging-*")))


if __name__ == "__main__":
    unittest.main()
