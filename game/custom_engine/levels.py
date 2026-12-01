"""Level data for the small Cof-Ai desktop engine.

Keep level geometry declarative: the renderer and physics code do not own level
layout. Coordinates use a 2,050 x 640 world with y increasing downward.
"""

from __future__ import annotations

from dataclasses import dataclass


WORLD_WIDTH = 2050.0


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    width: float
    height: float


@dataclass(frozen=True)
class Level:
    identifier: str
    name: str
    theme: str
    spawn: tuple[float, float]
    gate: tuple[float, float]
    platforms: tuple[Rect, ...]
    coins: tuple[tuple[float, float], ...]


LEVELS: tuple[Level, ...] = (
    Level("meadow-01", "Mosslight Crossing", "meadow", (96, 492), (1980, 318),
          (Rect(0, 550, 300, 90), Rect(385, 480, 175, 36), Rect(645, 405, 185, 36),
           Rect(900, 475, 330, 165), Rect(1285, 400, 230, 36), Rect(1580, 440, 160, 36), Rect(1810, 390, 240, 250)),
          ((220, 485), (438, 415), (705, 340), (970, 410), (1090, 410), (1350, 335), (1630, 375), (1750, 350), (1870, 325), (1970, 325))),
    Level("observatory-02", "Observatory Steps", "observatory", (96, 492), (1960, 263),
          (Rect(0, 550, 260, 90), Rect(330, 490, 165, 36), Rect(560, 420, 150, 36),
           Rect(770, 350, 150, 36), Rect(985, 420, 195, 36), Rect(1245, 330, 270, 36), Rect(1575, 400, 160, 36), Rect(1805, 335, 245, 305)),
          ((180, 480), (375, 425), (605, 355), (815, 285), (1030, 355), (1300, 265), (1410, 265), (1625, 335), (1860, 270), (1960, 270))),
    Level("cavern-03", "Crystal Relay", "cavern", (96, 492), (1980, 318),
          (Rect(0, 550, 300, 90), Rect(370, 480, 145, 36), Rect(580, 520, 155, 36),
           Rect(800, 450, 170, 36), Rect(1040, 470, 170, 36), Rect(1280, 470, 235, 36), Rect(1580, 430, 170, 36), Rect(1810, 390, 240, 250)),
          ((230, 480), (410, 415), (625, 455), (850, 385), (1090, 405), (1330, 405), (1430, 405), (1635, 365), (1870, 325), (1970, 325))),
    Level("canopy-04", "Lantern Canopy", "canopy", (96, 492), (1980, 258),
          (Rect(0, 550, 235, 90), Rect(300, 480, 150, 36), Rect(515, 420, 155, 36),
           Rect(735, 445, 150, 36), Rect(950, 390, 160, 36), Rect(1175, 330, 340, 36), Rect(1580, 390, 160, 36), Rect(1810, 330, 240, 310)),
          ((170, 480), (345, 415), (560, 355), (780, 380), (995, 325), (1220, 265), (1370, 265), (1630, 325), (1870, 265), (1970, 265))),
    Level("horizon-05", "Horizon Bridge", "horizon", (96, 492), (1980, 288),
          (Rect(0, 550, 275, 90), Rect(340, 500, 135, 36), Rect(540, 445, 135, 36),
           Rect(740, 390, 135, 36), Rect(940, 440, 165, 36), Rect(1170, 380, 345, 36), Rect(1580, 430, 160, 36), Rect(1810, 360, 240, 280)),
          ((205, 480), (380, 435), (580, 380), (780, 325), (980, 375), (1210, 315), (1380, 315), (1630, 365), (1870, 295), (1970, 295))),
)

THEMES = {
    "meadow": ("#14283a", "#356b67", "#89bf79"),
    "observatory": ("#17142e", "#554878", "#bca6dd"),
    "cavern": ("#101a32", "#254d72", "#65d2d6"),
    "canopy": ("#18273c", "#3f705a", "#d5b768"),
    "horizon": ("#2b1c3c", "#98525c", "#f3bc72"),
}
