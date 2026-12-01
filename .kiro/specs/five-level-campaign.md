# Five-level local campaign specification

## Scope

Deliver five small, original 2D platform levels in Cof-Ai's custom local Python/Tkinter engine:

1. Mosslight Crossing
2. Observatory Steps
3. Crystal Relay
4. Lantern Canopy
5. Horizon Bridge

Each level has a player spawn, a connected series of platforms, water hazards, coins, a lantern gate, and a clear route to the next level. Completing a gate saves game-only progress. It never completes a CLI quest.

## Player selection

The player may choose the teal fox, developer, or firefly bot at the home screen. The selected row from the original generated sprite sheet is used for idle, walk, and jump frames. Selection is local game state.

## Safety and quality

- Use original level layouts, names, art, and characters.
- Keep all game state under `%APPDATA%\CofAi`; do not write into a scanned workspace.
- Test level reachability with an automated small-agent playability check before accepting this milestone.
- Do not add external process execution or network features to the game.

## Acceptance

A player can select each of the three characters; move and jump through five reachable levels; collect coins; respawn after water; reach every gate; continue between levels; return to home; and retain coin, selection, and campaign progress after restart.

