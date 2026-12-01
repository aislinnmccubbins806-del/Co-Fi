"""Bundle canonical repository resources; optionally include host-native services."""
import os
from pathlib import Path
import shutil

from setuptools import setup
from setuptools.command.build_py import build_py
from setuptools.command.bdist_wheel import bdist_wheel

ROOT = Path(__file__).resolve().parent.parent
BUNDLE_NATIVE = os.environ.get('COFAI_BUNDLE_NATIVE') == '1'
NATIVE = ('cofai-command-core', 'cofai-provider-service', 'cofai-image',
          'cofai-agent-tool-mcp', 'cofai-craft-service', 'cofai-pixel-art',
          'cofai-youtube-service', 'cofai-verification-host')


class BuildResources(build_py):
    def run(self):
        super().run()
        package = Path(self.build_lib) / 'companion_cli'
        game = package / 'game'
        game.mkdir(parents=True, exist_ok=True)
        for name in ('__init__.py', 'main.py', 'levels.py', 'physics.py'):
            shutil.copy2(ROOT / 'game/custom_engine' / name, game / name)
        assets = game / 'assets'
        assets.mkdir(exist_ok=True)
        shutil.copy2(ROOT / 'game/cof-ai-player-select-v1.png', assets)
        for name in ('meadow.png', 'observatory.png', 'cavern.png', 'canopy-v1.png', 'horizon-v1.png'):
            shutil.copy2(ROOT / 'game/art/backgrounds' / name, assets / name)
        for relative in ('shared/role-templates.json', 'scripts/creative/blender_bridge.py',
                         'scripts/creative/blender-scene-example.json',
                         'scripts/probe-kiro-startup.py', 'scripts/probe-codex-startup.py'):
            destination = package / '_resources' / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / relative, destination)
        manuals = ROOT / 'docs/manual'
        if not (manuals / 'cli-reference.md').is_file() or not (manuals / 'getting-started.md').is_file():
            raise RuntimeError('Canonical CLI manuals are missing from the build checkout')
        for source in manuals.glob('*.md'):
            destination = package / '_resources/docs/manual' / source.name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
        # Reject stale native outputs from a prior build rather than silently
        # shipping them in a supposedly platform-independent wheel.
        target = package / '_native'
        if target.exists():
            raise RuntimeError('Native build output already exists; use a fresh build directory')
        if BUNDLE_NATIVE:
            target.mkdir(parents=True)
            suffix = '.exe' if os.name == 'nt' else ''
            for name in NATIVE:
                shutil.copy2(ROOT / '.tools/cofai-rust-target/release' / (name + suffix), target)


class NativeWheel(bdist_wheel):
    def finalize_options(self):
        super().finalize_options()
        if BUNDLE_NATIVE:
            self.root_is_pure = False

    def get_tag(self):
        python, abi, platform = super().get_tag()
        return ('py3', 'none', platform) if BUNDLE_NATIVE else (python, abi, platform)


setup(cmdclass={'build_py': BuildResources, 'bdist_wheel': NativeWheel})
