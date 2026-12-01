# Core loop specification

## Requirements

- A user selects a local project and sees what the sweep inspected.
- The app presents one evidence-linked quest with a completion condition.
- The user can accept, skip, block, or complete the quest explicitly.
- The game provides a short playable route and reacts to game progress.
- Completing a game level never silently changes project quest status.
- Project and game state persist locally and independently.

## Acceptance

A fresh user can initialize a fixture project, sweep it, inspect a quest and its evidence, record a state transition, play the meadow, and relaunch with local game progress intact.

