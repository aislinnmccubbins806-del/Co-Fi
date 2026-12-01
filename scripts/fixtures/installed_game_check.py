"""Exercise the installed game's real companion calls without model access."""
from pathlib import Path
import sys

from companion_cli.game.main import CofAiGame, _source_root, _asset_path


def check(workspace):
    assert _source_root() is None
    assert _asset_path('cof-ai-player-select-v1.png').is_relative_to(Path(sys.prefix))
    workspace.mkdir()
    todo = workspace / 'TODO.md'
    todo.write_text('- [ ] Verify packaged game integration\n', encoding='utf-8')
    before = todo.read_bytes()
    shadow = workspace / 'companion_cli'
    shadow.mkdir()
    (shadow / '__init__.py').write_text('raise RuntimeError("Project module must not replace installed CLI")\n', encoding='utf-8')
    game = CofAiGame.__new__(CofAiGame)
    game.workspace = workspace
    game._run_companion('init')
    game._run_companion('sweep')
    quest = game._run_companion('next-quest')
    assert quest['id']
    game._run_companion('accept', str(quest['id']))
    completed = game._run_companion('complete', str(quest['id']))
    assert completed['status'] == 'completed'
    exported = game._run_companion('export')
    assert exported['quest']['id'] == quest['id'] and exported['quest']['status'] == 'completed'
    assert todo.read_bytes() == before and sorted(p.name for p in workspace.iterdir()) == ['TODO.md', 'companion_cli']
    print('Installed game init/sweep/quest/accept/complete/export passed; workspace fixture unchanged.')


if __name__ == '__main__':
    check(Path(sys.argv[1]).resolve())
