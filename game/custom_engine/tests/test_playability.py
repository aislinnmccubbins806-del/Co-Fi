"""Headless playthrough checks for the custom Cof-Ai engine."""

from __future__ import annotations

import unittest
import json
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

from game.custom_engine.levels import LEVELS, Level, Rect
from game.custom_engine.main import CofAiGame
from game.custom_engine.physics import PLAYER_HEIGHT, PLAYER_WIDTH, Player, step, touches_gate


def standing_on(player: Player, platform: Rect) -> bool:
    return (
        player.on_ground
        and abs(player.y - (platform.y - PLAYER_HEIGHT)) < 0.01
        and player.x + PLAYER_WIDTH > platform.x
        and player.x < platform.x + platform.width
    )


def play_route(level: Level) -> Player:
    """A tiny deterministic agent that follows the intended platform sequence."""
    player = Player.at_spawn(level)
    dt = 1.0 / 120.0
    for _ in range(300):
        step(player, level, 0, False, dt)
        if standing_on(player, level.platforms[0]):
            break
    else:
        raise AssertionError("player never settled on the start platform")

    for current, target in zip(level.platforms, level.platforms[1:]):
        for _ in range(900):
            # Every route deliberately progresses left-to-right; holding right
            # is the least assumption-heavy controller for this simple game.
            direction = 1
            # Walk to the departure edge first, then jump. This is the same
            # simple input a human uses to make a maximum-distance platform
            # jump and avoids claiming a route is impossible merely because
            # an agent jumped from the middle of a platform.
            at_departure_edge = player.x + PLAYER_WIDTH >= current.x + current.width - 3
            jump = player.on_ground and standing_on(player, current) and at_departure_edge
            reset = step(player, level, direction, jump, dt)
            if reset:
                raise AssertionError(f"agent fell before reaching {target}")
            if standing_on(player, target):
                break
        else:
            raise AssertionError(f"agent could not land on {target}")
    return player


class CustomEnginePlayabilityTests(unittest.TestCase):
    def test_failed_refresh_cannot_leave_an_old_quest_actionable(self):
        for failure_step in range(3):
            game = CofAiGame.__new__(CofAiGame)
            game.cli_state = {'summary': 'old project'}
            game.cli_quest = {'id': 'old-quest', 'status': 'accepted'}
            results = [{'ok': True}, {'summary': 'new project'}, {'id': 'new-quest'}]
            results[failure_step] = RuntimeError('fixture failure')
            with self.subTest(failure_step=failure_step), \
                 patch.object(game, '_set_workbench_workspace', return_value=True), \
                 patch.object(game, '_run_companion', side_effect=results) as run:
                game._initialize_and_sweep()
                self.assertIsNone(game.cli_state)
                self.assertIsNone(game.cli_quest)
                self.assertIn('Workbench error', game.workbench_status)
                calls = run.call_count
                game._transition_quest('complete')
                self.assertEqual(run.call_count, calls)
                self.assertIn('Run a sweep first', game.workbench_status)

    def test_player_gets_exactly_two_jumps_before_landing(self) -> None:
        level = LEVELS[0]
        player = Player(x=100, y=level.platforms[0].y - PLAYER_HEIGHT, on_ground=True, jumps_used=0)

        step(player, level, 0, True, 1.0 / 120.0)
        self.assertEqual(player.jumps_used, 1)
        first_launch_velocity = player.vy
        self.assertLess(first_launch_velocity, 0)

        step(player, level, 0, False, 1.0 / 120.0)
        step(player, level, 0, True, 1.0 / 120.0)
        self.assertEqual(player.jumps_used, 2)
        self.assertLess(player.vy, first_launch_velocity + 20, "second jump should refresh upward velocity")

        step(player, level, 0, False, 1.0 / 120.0)
        third_jump_velocity = player.vy
        step(player, level, 0, True, 1.0 / 120.0)
        self.assertEqual(player.jumps_used, 2)
        self.assertGreater(player.vy, third_jump_velocity, "a third mid-air jump must be rejected")

    def test_agent_beats_all_five_routes(self) -> None:
        for level in LEVELS:
            with self.subTest(level=level.name):
                player = play_route(level)
                # Walk on the last platform until the centered lantern trigger overlaps.
                for _ in range(500):
                    if touches_gate(player, level):
                        break
                    direction = 1 if player.x < level.gate[0] else -1
                    step(player, level, direction, False, 1.0 / 120.0)
                self.assertTrue(touches_gate(player, level), "agent could not reach the lantern gate")

    def test_level_contract_is_five_ordered_routes(self) -> None:
        self.assertEqual(len(LEVELS), 5)
        for level in LEVELS:
            with self.subTest(level=level.name):
                self.assertGreaterEqual(len(level.platforms), 5)
                self.assertGreaterEqual(len(level.platforms), 7, "each expanded route needs a meaningful finale")
                self.assertGreaterEqual(len(level.coins), 10)
                self.assertEqual(level.platforms[0].x, 0)
                self.assertTrue(all(a.x < b.x for a, b in zip(level.platforms, level.platforms[1:])))
                self.assertGreaterEqual(level.gate[0], level.platforms[-1].x)
                self.assertLessEqual(level.gate[0], level.platforms[-1].x + level.platforms[-1].width)

    def test_progress_save_loads_only_valid_local_values(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            save_path = Path(temporary_directory) / "custom-engine-save.json"
            save_path.write_text(json.dumps({"character": 2, "level": 4, "coins": 17}), encoding="utf-8")
            with patch.object(CofAiGame, "_save_path", return_value=save_path):
                game = CofAiGame()
                try:
                    game.root.withdraw()
                    self.assertEqual((game.character, game.level_index, game.total_coins), (2, 4, 17))
                finally:
                    game.root.destroy()

    def test_each_character_can_be_selected_before_play(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            save_path = Path(temporary_directory) / "custom-engine-save.json"
            for character_key, expected_index in (("1", 0), ("2", 1), ("3", 2)):
                with self.subTest(character=character_key), patch.object(CofAiGame, "_save_path", return_value=save_path):
                    game = CofAiGame()
                    try:
                        game.root.withdraw()
                        game.keys = {character_key}
                        game.tick()
                        self.assertEqual(game.character, expected_index)
                        game.keys = {"return"}
                        game.tick()
                        self.assertEqual(game.screen, "play")
                    finally:
                        game.root.destroy()

    def test_agent_deck_launches_only_the_explicit_provider_with_argument_array(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            workspace = Path(temporary_directory)
            save_path = workspace / "custom-engine-save.json"
            with patch.object(CofAiGame, "_save_path", return_value=save_path):
                game = CofAiGame(workspace)
                try:
                    game.root.withdraw()
                    game.provider_paths = {"codex": "codex.exe", "kiro": "kiro-cli.exe"}
                    game.provider = "codex"
                    game.command_entry.insert(0, "Inspect this workspace")
                    with patch("game.custom_engine.main.subprocess.Popen") as launch:
                        game._launch_provider()
                    arguments, keyword_arguments = launch.call_args
                    self.assertEqual(arguments[0], ["codex.exe", "Inspect this workspace"])
                    self.assertEqual(keyword_arguments["cwd"], str(workspace.resolve()))
                    self.assertNotIn("shell", keyword_arguments)

                    game.provider = "kiro"
                    game.command_entry.delete(0, "end")
                    with patch("game.custom_engine.main.subprocess.Popen") as launch:
                        game._launch_provider()
                    self.assertEqual(launch.call_args.args[0], ["kiro-cli.exe", "chat"])
                finally:
                    game.root.destroy()

    @unittest.skipUnless(os.name == 'nt', 'The interactive hub currently requires Windows')
    def test_agent_deck_opens_unified_hub_without_sending_prompt(self) -> None:
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            with patch.object(CofAiGame, '_save_path', return_value=workspace / 'save.json'):
                game = CofAiGame(workspace)
                try:
                    game.root.withdraw()
                    game.command_entry.insert(0, 'private draft')
                    with patch('game.custom_engine.main.subprocess.Popen') as launch:
                        game.hub_button.invoke()
                    arguments, options = launch.call_args
                    self.assertEqual(arguments[0], [os.sys.executable, '-m', 'companion_cli.hub.terminal',
                                                    '--workspace', str(workspace.resolve())])
                    self.assertNotIn('private draft', str(arguments))
                    self.assertNotIn('shell', options)
                    self.assertTrue(options['env']['PYTHONPATH'].split(os.pathsep)[0].endswith(os.path.join('agent-cli', 'src')))
                    self.assertIn('no prompt was sent', game.agent_status)
                    game._on_key_press(SimpleNamespace(widget=game.hub_button, keysym='Return'))
                    self.assertNotIn('return', game.keys)
                    with patch('game.custom_engine.main.subprocess.Popen', side_effect=OSError('test failure')):
                        game.hub_button.invoke()
                    self.assertIn('Could not open Cof-Ai Hub', game.agent_status)
                finally:
                    game.root.destroy()

    def test_workbench_runs_real_local_cli_flow_without_writing_workspace_state(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            workspace = root / "sample-project"
            workspace.mkdir()
            (workspace / "TODO.md").write_text("- [ ] Add a project welcome note\n", encoding="utf-8")
            app_data = root / "appdata"
            save_path = root / "custom-engine-save.json"
            with patch.dict(os.environ, {"LOCALAPPDATA": str(app_data)}), patch.object(CofAiGame, "_save_path", return_value=save_path):
                game = CofAiGame(workspace)
                try:
                    game.root.withdraw()
                    game.workspace_entry.delete(0, "end")
                    game.workspace_entry.insert(0, str(workspace))
                    game._initialize_and_sweep()
                    self.assertEqual(game.cli_state["signals"]["unfinishedTasks"], 1)
                    self.assertEqual(game.cli_quest["status"], "proposed")
                    self.assertFalse((workspace / ".cof-ai").exists())
                    arguments = game._companion_arguments("sweep")
                    self.assertEqual(arguments[:4], [os.sys.executable, "-m", "companion_cli.main", "sweep"])
                    self.assertEqual(arguments[-2:], ["--workspace", str(workspace.resolve())])
                    game._transition_quest("accept")
                    self.assertEqual(game.cli_quest["status"], "accepted")
                    game._transition_quest("complete")
                    self.assertEqual(game.cli_quest["status"], "completed")
                    exported = game._run_companion('export')
                    self.assertEqual(exported['quest']['id'], game.cli_quest['id'])
                    self.assertEqual(exported['quest']['status'], 'completed')
                    self.assertEqual(sorted(p.name for p in workspace.iterdir()), ['TODO.md'])
                finally:
                    game.root.destroy()


if __name__ == "__main__":
    unittest.main(verbosity=2)
