"""Static integrity checks for the shipped Cof-Ai Godot campaign."""

from __future__ import annotations

import struct
import unittest
from pathlib import Path


GODOT_ROOT = Path(__file__).resolve().parents[1]


def png_size(path: Path) -> tuple[int, int]:
	header = path.read_bytes()[:24]
	if header[:8] != b"\x89PNG\r\n\x1a\n":
		raise ValueError("not a PNG")
	return struct.unpack(">II", header[16:24])


class CampaignIntegrityTests(unittest.TestCase):
	def test_active_scenes_reference_current_scripts(self) -> None:
		home = (GODOT_ROOT / "scenes" / "home.tscn").read_text(encoding="utf-8")
		meadow = (GODOT_ROOT / "scenes" / "meadow.tscn").read_text(encoding="utf-8")
		self.assertIn('path="res://scripts/home_v2.gd"', home)
		self.assertIn('path="res://scripts/campaign.gd"', meadow)

	def test_campaign_references_every_required_game_system(self) -> None:
		campaign = (GODOT_ROOT / "scripts" / "campaign.gd").read_text(encoding="utf-8")
		for path in ["player_v3.gd", "coin.gd", "companion.gd", "hazard.gd", "finish_gate.gd"]:
			self.assertIn(path, campaign)
		self.assertIn("CofAiLevelData", campaign)

	def test_player_sheet_matches_the_declared_three_by_four_atlas(self) -> None:
		sheet = GODOT_ROOT / "assets" / "characters" / "cof-ai-player-select-v1.png"
		self.assertEqual(png_size(sheet), (1448, 1086))
		player = (GODOT_ROOT / "scripts" / "player_v3.gd").read_text(encoding="utf-8")
		self.assertIn("const FRAME_SIZE := Vector2(362, 362)", player)
		self.assertIn("clampi(character_index, 0, 2)", player)
		self.assertIn("frame = 3", player)


if __name__ == "__main__":
	unittest.main(verbosity=2)
