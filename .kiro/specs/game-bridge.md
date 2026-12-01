# Local game/CLI bridge specification

## Requirements

- The custom local game launches the installed CLI only through argument arrays, never shell interpolation.
- Workspace selection is an explicit user choice.
- The app parses only valid JSON success output and displays bounded errors.
- CLI state remains authoritative for quests; the custom game persists only game progress under `%APPDATA%\CofAi`.
- Provider discovery never invokes found commands. Handoff output is reviewable and is not sent automatically.
- The Agent Deck can switch between available provider CLIs and launch only the explicitly selected provider in a new interactive terminal rooted at the user's chosen workspace. An optional opening prompt is one argument, never shell text. The deck must not auto-launch providers or bypass provider approval/trust prompts.

## Acceptance

The local game can initialize and sweep a fixture workspace, display summary/evidence/quest, record an explicit quest transition, and run the campaign without a network connection.

