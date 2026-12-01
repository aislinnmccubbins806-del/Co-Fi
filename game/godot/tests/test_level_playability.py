"""Deterministic route check for Cof-Ai's five campaign levels.

This models the player constants in ``player_v3.gd`` using the same ballistic
jump motion. It validates the intended left-to-right platform route and gate
reachability before an editor/runtime playtest.
"""

from __future__ import annotations

import math
import re
import unittest
from dataclasses import dataclass
from pathlib import Path


GODOT_ROOT = Path(__file__).resolve().parents[1]
LEVEL_DATA = GODOT_ROOT / "scripts" / "level_data.gd"
PLAYER_SCRIPT = GODOT_ROOT / "scripts" / "player_v3.gd"
GATE_SCRIPT = GODOT_ROOT / "scripts" / "finish_gate.gd"

SPEED = 265.0
JUMP_VELOCITY = -510.0
GRAVITY = 1350.0
PLAYER_HALF_WIDTH = 15.0
PLAYER_HALF_HEIGHT = 22.0


@dataclass(frozen=True)
class Platform:
    x: float
    y: float
    width: float
    height: float

    @property
    def landing_y(self) -> float:
        return self.y - PLAYER_HALF_HEIGHT

    @property
    def departure_x(self) -> float:
        return self.x + self.width - PLAYER_HALF_WIDTH

    @property
    def arrival_x(self) -> float:
        return self.x + PLAYER_HALF_WIDTH

    @property
    def player_center_interval(self) -> tuple[float, float]:
        """Horizontal player-centre positions that keep its collision box on this platform."""
        return (self.arrival_x, self.departure_x)


def parse_levels() -> list[tuple[str, list[Platform], tuple[float, float]]]:
    source = LEVEL_DATA.read_text(encoding="utf-8")
    blocks = re.findall(r'"name": "([^"]+)".*?"gate": Vector2\(([^,]+), ([^)]+)\).*?"platforms": \[(.*?)\],\s*"coins"', source, re.DOTALL)
    result = []
    for name, gate_x, gate_y, platform_text in blocks:
        platforms = [Platform(*map(float, match)) for match in re.findall(r"Rect2\(([^,]+), ([^,]+), ([^,]+), ([^)]+)\)", platform_text)]
        result.append((name, platforms, (float(gate_x), float(gate_y))))
    return result


def descending_flight_time(start_y: float, target_y: float) -> float:
    # target_y = start_y + jump_velocity*t + 0.5*gravity*t^2.
    discriminant = JUMP_VELOCITY**2 - 2.0 * GRAVITY * (start_y - target_y)
    if discriminant < 0:
        return -1.0
    return (-JUMP_VELOCITY + math.sqrt(discriminant)) / GRAVITY


class LevelPlayabilityTests(unittest.TestCase):
    def test_model_matches_shipped_player_and_gate_constraints(self) -> None:
        player_source = PLAYER_SCRIPT.read_text(encoding="utf-8")
        gate_source = GATE_SCRIPT.read_text(encoding="utf-8")
        self.assertRegex(player_source, r"const SPEED := 265\.0")
        self.assertRegex(player_source, r"const JUMP_VELOCITY := -510\.0")
        self.assertRegex(player_source, r"const GRAVITY := 1350\.0")
        self.assertIn("shape.size = Vector2(30, 44)", player_source)
        self.assertIn("shape.size = Vector2(58, 150)", gate_source)

    def test_level_data_contains_five_complete_routes(self) -> None:
        levels = parse_levels()
        self.assertEqual(len(levels), 5)
        for name, platforms, gate in levels:
            with self.subTest(level=name):
                self.assertGreaterEqual(len(platforms), 5)
                self.assertTrue(all(first.x < second.x for first, second in zip(platforms, platforms[1:])))
                self.assertGreaterEqual(gate[0], platforms[-1].x)
                self.assertLessEqual(gate[0], platforms[-1].x + platforms[-1].width)

    def test_agent_can_follow_every_platform_route(self) -> None:
        for name, platforms, _gate in parse_levels():
            with self.subTest(level=name):
                for hop, (current, following) in enumerate(zip(platforms, platforms[1:]), start=1):
                    time = descending_flight_time(current.landing_y, following.landing_y)
                    distance = following.arrival_x - current.departure_x
                    with self.subTest(hop=hop):
                        self.assertGreater(time, 0.0, "landing height has no valid descending jump")
                        self.assertLessEqual(
                            distance,
                            SPEED * time,
                            (
                                "adjacent platforms exceed the player's full-speed jump envelope: "
                                f"need {distance:.1f}px, have {SPEED * time:.1f}px in {time:.3f}s"
                            ),
                        )

    def test_gate_is_reachable_from_final_platform(self) -> None:
        for name, platforms, gate in parse_levels():
            with self.subTest(level=name):
                final_platform = platforms[-1]
                player_left, player_right = final_platform.player_center_interval
                # finish_gate.gd uses a 58x150 Area2D. A player collision box is
                # 30x44, so their centres may be separated by 44px horizontally
                # and 97px vertically while still overlapping.
                self.assertLessEqual(player_left, gate[0] + 44.0)
                self.assertGreaterEqual(player_right, gate[0] - 44.0)
                player_top = final_platform.landing_y - PLAYER_HALF_HEIGHT
                player_bottom = final_platform.landing_y + PLAYER_HALF_HEIGHT
                gate_top, gate_bottom = gate[1] - 75.0, gate[1] + 75.0
                self.assertLessEqual(player_top, gate_bottom)
                self.assertGreaterEqual(player_bottom, gate_top)


if __name__ == "__main__":
    unittest.main(verbosity=2)
