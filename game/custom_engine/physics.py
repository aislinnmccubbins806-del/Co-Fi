"""Small deterministic platformer physics, independent of Tkinter."""

from __future__ import annotations

from dataclasses import dataclass

from .levels import WORLD_WIDTH, Level

PLAYER_WIDTH = 30.0
PLAYER_HEIGHT = 44.0
MOVE_SPEED = 265.0
JUMP_SPEED = -510.0
GRAVITY = 1350.0
FALL_RESET_Y = 720.0


@dataclass
class Player:
    x: float
    y: float
    vx: float = 0.0
    vy: float = 0.0
    on_ground: bool = False
    jumps_used: int = 2

    @classmethod
    def at_spawn(cls, level: Level) -> "Player":
        return cls(*level.spawn)

    def respawn(self, level: Level) -> None:
        self.x, self.y = level.spawn
        self.vx = self.vy = 0.0
        self.on_ground = False
        # A respawn falls back onto the starting platform before a new jump
        # budget is granted. This prevents free mid-air jumps on a reset.
        self.jumps_used = 2


def overlaps(ax: float, ay: float, aw: float, ah: float, bx: float, by: float, bw: float, bh: float) -> bool:
    return ax < bx + bw and ax + aw > bx and ay < by + bh and ay + ah > by


def step(player: Player, level: Level, direction: int, jump_pressed: bool, dt: float) -> bool:
    """Advance one bounded physics step and return whether a reset occurred."""
    dt = min(max(dt, 0.0), 1.0 / 30.0)
    direction = max(-1, min(1, direction))
    player.vx = direction * MOVE_SPEED
    # One launch from the floor and one controlled mid-air launch. The counter
    # is reset only after a verified platform landing below.
    if jump_pressed and (player.on_ground or player.jumps_used < 2):
        player.vy = JUMP_SPEED
        player.jumps_used += 1
        player.on_ground = False

    previous_bottom = player.y + PLAYER_HEIGHT
    player.vy += GRAVITY * dt
    player.x += player.vx * dt
    player.y += player.vy * dt
    player.x = max(0.0, min(player.x, WORLD_WIDTH - PLAYER_WIDTH))
    player.on_ground = False

    if player.vy >= 0.0:
        for platform in level.platforms:
            if (previous_bottom <= platform.y <= player.y + PLAYER_HEIGHT
                    and player.x + PLAYER_WIDTH > platform.x
                    and player.x < platform.x + platform.width):
                player.y = platform.y - PLAYER_HEIGHT
                player.vy = 0.0
                player.on_ground = True
                player.jumps_used = 0
                break

    if player.y > FALL_RESET_Y:
        player.respawn(level)
        return True
    return False


def touches_gate(player: Player, level: Level) -> bool:
    gate_x, gate_y = level.gate
    # Gates are centered at their data coordinate, matching the drawn lantern
    # and keeping the trigger geometry independent from presentation.
    return overlaps(player.x, player.y, PLAYER_WIDTH, PLAYER_HEIGHT, gate_x - 29, gate_y - 75, 58, 150)
