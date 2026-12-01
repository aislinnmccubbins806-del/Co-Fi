"""Verify an editable CLI checkout in a fresh venv without downloads or providers."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import venv
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', action='store_true', help='Create a disposable checkout and virtual environment under .tools')
    parser.add_argument('--with-rust', action='store_true', help='Copy built Rust services and verify native roles, transport and image packaging')
    parser.add_argument('--wheel', action='store_true', help='Install a standalone wheel and move copied source out of its original location')
    parser.add_argument('--blender', action='store_true', help='Authorize a disposable Blender scene/render through the installed hub (requires --with-rust)')
    args = parser.parse_args()
    if not args.run:
        parser.error('--run is required')
    if args.blender and not args.with_rust:
        parser.error('--blender requires --with-rust')
    base = Path(tempfile.mkdtemp(prefix='clean-cli-install-', dir=ROOT / '.tools'))
    checkout = base / 'checkout'
    package = checkout / 'agent-cli'
    package.mkdir(parents=True)
    report = {'passed': False, 'checks': [], 'scope':
              ('Standalone wheel in a fresh Python environment; existing host Python/build tooling and prebuilt native services, not a clean-machine certification'
               if args.wheel else 'Fresh editable Python environment, existing host Python/build tooling; not a clean-machine or standalone-wheel certification')}
    print('Artifacts:', base, flush=True)
    environment = dict(os.environ)
    for key in ('PYTHONPATH', 'PYTHONHOME', 'VIRTUAL_ENV', 'COFAI_EXPERIMENTAL_RUST_PROVIDER_SERVICE'):
        environment.pop(key, None)
    environment.update(PYTHONNOUSERSITE='1', PIP_NO_INDEX='1', PIP_DISABLE_PIP_VERSION_CHECK='1',
                       LOCALAPPDATA=str(base / 'appdata'), XDG_DATA_HOME=str(base / 'appdata'))

    def run(label, argv, cwd=base, env=None, timeout=120):
        result = subprocess.run([str(a) for a in argv], cwd=cwd, env=environment if env is None else env,
                                capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout)
        report['checks'].append({'name': label, 'exit_code': result.returncode,
                                 'stdout': result.stdout[-12000:], 'stderr': result.stderr[-4000:]})
        if result.returncode:
            raise RuntimeError(label + ' failed: ' + result.stderr[-1500:])
        print(label + ': passed', flush=True)
        return result.stdout

    try:
        for name in ('pyproject.toml', 'README.md', 'setup.py'):
            shutil.copy2(ROOT / 'agent-cli' / name, package / name)
        shutil.copytree(ROOT / 'agent-cli/src', package / 'src', ignore=shutil.ignore_patterns('__pycache__', '*.egg-info'))
        shutil.copytree(ROOT / 'shared', checkout / 'shared')
        shutil.copytree(ROOT / 'docs/manual', checkout / 'docs/manual')
        shutil.copytree(ROOT / 'scripts/creative', checkout / 'scripts/creative', ignore=shutil.ignore_patterns('__pycache__'))
        for name in ('probe-kiro-startup.py', 'probe-codex-startup.py'):
            shutil.copy2(ROOT / 'scripts' / name, checkout / 'scripts' / name)
        shutil.copytree(ROOT / 'game/custom_engine', checkout / 'game/custom_engine', ignore=shutil.ignore_patterns('__pycache__', 'tests', 'assets'))
        shutil.copytree(ROOT / 'game/art/backgrounds', checkout / 'game/art/backgrounds')
        shutil.copy2(ROOT / 'game/cof-ai-player-select-v1.png', checkout / 'game/cof-ai-player-select-v1.png')
        shutil.copy2(ROOT / 'cof-ai.cmd', checkout / 'cof-ai.cmd')
        report['rust_included'] = args.with_rust
        report['standalone_wheel'] = args.wheel
        if args.with_rust:
            native = checkout / '.tools/cofai-rust-target/release'
            native.mkdir(parents=True)
            suffix = '.exe' if os.name == 'nt' else ''
            for name in ('cofai-command-core', 'cofai-provider-service', 'cofai-image',
                         'cofai-agent-tool-mcp', 'cofai-craft-service', 'cofai-pixel-art',
                         'cofai-youtube-service', 'cofai-verification-host'):
                shutil.copy2(ROOT / '.tools/cofai-rust-target/release' / (name + suffix), native)
        wheels = base / 'wheels'
        wheels.mkdir()
        # Build the editable wheel using the already installed host build tooling.
        # Install that wheel with the fresh venv's pip, which generates its own entrypoints.
        build_env = dict(os.environ, PIP_NO_INDEX='1')
        build_env.pop('PYTHONPATH', None)
        build_env['COFAI_BUNDLE_NATIVE'] = '1' if args.wheel and args.with_rust else '0'
        builder = 'build_wheel' if args.wheel else 'build_editable'
        run('Standalone wheel build' if args.wheel else 'Editable wheel build', [sys.executable, '-c',
            f'import setuptools.build_meta as b,sys; b.{builder}(sys.argv[1])', wheels], package, build_env)
        wheel, = wheels.glob('*.whl')
        report['wheel'] = wheel.name
        if args.wheel and args.with_rust and wheel.name.endswith('-any.whl'):
            raise RuntimeError('Native wheel incorrectly tagged as platform independent')
        if args.wheel and args.with_rust:
            hashes = []
            with zipfile.ZipFile(wheel) as archive:
                entries = [name for name in archive.namelist()
                           if '/companion_cli/_native/' in '/' + name and not name.endswith('/')]
                expected = {path.name: path for path in native.iterdir() if path.is_file()}
                if len(entries) != len(expected) or {Path(name).name for name in entries} != set(expected):
                    raise RuntimeError('Packaged native binary set differs from the selected build')
                for name in entries:
                    digest = hashlib.sha256(archive.read(name)).hexdigest()
                    if digest != hashlib.sha256(expected[Path(name).name].read_bytes()).hexdigest():
                        raise RuntimeError('Packaged native binary differs from the selected build: ' + name)
                    hashes.append({'name': Path(name).name, 'sha256': digest})
            report['native_hashes'] = hashes
        if args.wheel:
            hashes = []
            with zipfile.ZipFile(wheel) as archive:
                entries = [name for name in archive.namelist()
                           if '/companion_cli/_resources/docs/manual/' in '/' + name and not name.endswith('/')]
                expected = {path.name: path for path in (checkout / 'docs/manual').glob('*.md')}
                if len(entries) != len(expected) or {Path(name).name for name in entries} != set(expected):
                    raise RuntimeError('Packaged manual set differs from the build checkout')
                for name in entries:
                    digest = hashlib.sha256(archive.read(name)).hexdigest()
                    if digest != hashlib.sha256(expected[Path(name).name].read_bytes()).hexdigest():
                        raise RuntimeError('Packaged manual differs from the build checkout: ' + name)
                    hashes.append({'name': Path(name).name, 'sha256': digest})
            report['manual_hashes'] = hashes
            hashes = []
            with zipfile.ZipFile(wheel) as archive:
                for name in ('probe-kiro-startup.py', 'probe-codex-startup.py'):
                    entries = [item for item in archive.namelist()
                               if item.endswith('/companion_cli/_resources/scripts/' + name)]
                    if len(entries) != 1:
                        raise RuntimeError('Packaged startup probe missing or duplicated: ' + name)
                    digest = hashlib.sha256(archive.read(entries[0])).hexdigest()
                    if digest != hashlib.sha256((checkout / 'scripts' / name).read_bytes()).hexdigest():
                        raise RuntimeError('Packaged startup probe differs from source: ' + name)
                    hashes.append({'name': name, 'sha256': digest})
            report['probe_hashes'] = hashes
        target = checkout / '.venv'
        venv.EnvBuilder(with_pip=True).create(target)
        python = target / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
        run('Offline install into fresh venv', [python, '-m', 'pip', 'install', '--no-index', '--no-deps', wheel])
        if args.wheel:
            # The exact disposable paths are known; rename only the copied source,
            # never the user's repository. Installed code must work without it.
            destination = base / 'source-not-at-build-location'
            if not package.resolve().is_relative_to(base.resolve()) or not destination.resolve().is_relative_to(base.resolve()):
                raise RuntimeError('Disposable source move escaped installation artifact directory')
            package.rename(destination)
        run('Interpreter isolation', [python, '-c',
            'import sys,site; assert sys.prefix != sys.base_prefix; assert not site.ENABLE_USER_SITE'])
        scripts = python.parent
        companion = scripts / ('companion.exe' if os.name == 'nt' else 'companion')
        run('Installed companion entrypoint', [companion, '--help'])
        run('Installed hub entrypoint', [scripts / ('cof-ai-hub.exe' if os.name == 'nt' else 'cof-ai-hub'), '--help'])
        for alias in ('cof-ai', 'coff-ai'):
            run('Installed ' + alias + ' command', [scripts / (alias + ('.exe' if os.name == 'nt' else '')), '--help'])
        game = scripts / ('cof-ai-game.exe' if os.name == 'nt' else 'cof-ai-game')
        run('Installed game help without a window', [game, '--help'])
        run('Installed custom game assets and frames', [game, '--smoke-test'])
        run('Installed code location and role templates', [python, '-c',
            'from pathlib import Path; import companion_cli; from companion_cli.hub.terminal import Hub; '
            'import sys; assert Path(companion_cli.__file__).resolve().is_relative_to(Path(sys.argv[1])); '
            'assert "caffie" in Hub._role_templates()', target if args.wheel else package])
        workspace = base / 'user project'
        workspace.mkdir()
        (workspace / 'TODO.md').write_text('- [ ] Verify installation fixture\n', encoding='utf-8')
        run('Installed manuals without provider access', [python, '-c',
            'from pathlib import Path; from companion_cli.hub.manual import TOPICS,read_topic; '
            'from companion_cli.hub.terminal import Hub; import sys; '
            'assert all(len(read_topic(topic)) > 100 for topic in TOPICS); '
            'hub=Hub(Path(sys.argv[1])); '
            'assert hub.submit("/manual cli-reference"), hub.notice; '
            'assert any("/manual" in line for line in hub.system_lines); '
            'assert not hub.manager.sessions; hub.close()', workspace])
        before = (workspace / 'TODO.md').read_bytes()
        for command in ('init', 'sweep', 'next-quest', 'export'):
            json.loads(run('Companion ' + command, [companion, command, '--workspace', workspace]))
        if (workspace / 'TODO.md').read_bytes() != before or sorted(p.name for p in workspace.iterdir()) != ['TODO.md']:
            raise RuntimeError('Companion altered the project fixture')
        if os.name == 'nt' and not args.wheel:
            run('Source launcher help using copied checkout', [checkout / 'cof-ai.cmd', '--help'])
        if args.with_rust:
            checks = base / 'installed_rust_check.py'
            fixture = base / 'acp_fixture.py'
            shutil.copy2(ROOT / 'scripts/fixtures/installed_rust_check.py', checks)
            shutil.copy2(ROOT / 'scripts/fixtures/acp_setup_preview.py', fixture)
            run('Installed Rust roles, doctor, provider and images', [python, checks, checkout, fixture])
        if args.blender:
            checks = base / 'installed_blender_check.py'
            shutil.copy2(ROOT / 'scripts/fixtures/installed_blender_check.py', checks)
            run('Installed Blender review, denial and creation', [python, checks, base / 'blender workspace'], timeout=240)
        if args.wheel:
            checks = base / 'installed_game_check.py'
            shutil.copy2(ROOT / 'scripts/fixtures/installed_game_check.py', checks)
            run('Installed game companion workflow', [python, checks, base / 'game project'])
        report['passed'] = True
    except Exception as error:
        report['error'] = str(error)
        print('Stopped:', error, flush=True)
    finally:
        (base / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        print('Report:', base / 'report.json', flush=True)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
