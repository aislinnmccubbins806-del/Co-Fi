# Five-level campaign milestone

## Accepted scope

Cof-Ai now has a small local platforming campaign: five original routes, three selectable player appearances, coins, hazards, companion reactions, lantern gates, and local campaign progress.

## Implementation evidence

- Route definitions are centralized in `game/godot/scripts/level_data.gd` and are built by `campaign.gd`.
- The player sheet is an original generated 3-by-4 atlas: Teal fox, Developer, and Firefly bot, each with idle, left, right, and jump frames.
- `test_level_playability.py` models the shipped jump and movement values for every required route transition.
- `test_campaign_integrity.py` verifies the active scenes, campaign systems, and atlas dimensions.
- `python -m unittest discover -s game/godot/tests -v` passed all seven checks on 2026-10-30.

## Playtest result and remaining work

A smaller review agent modeled a complete route through every level. Its first pass found three upward jumps above the player's maximum reachable height; the Crystal Relay and Lantern Canopy layouts were lowered and the rerun passed. A real Godot editor/runtime playthrough remains required because no Godot executable is installed in this workspace.

The Downloads folder had no common audio files at its top level when checked, so no music was copied or altered. Music can be added later once its location is known.

## Visual expansion, 2026-10-31

The custom engine now uses the supplied meadow, observatory, and cavern concept scenes as local background art. Original canopy and horizon backdrops complete the five-theme set. Every route was expanded to nine platforms, ten coins, and a deeper final gate while keeping the level geometry and collision logic separate from decoration.
