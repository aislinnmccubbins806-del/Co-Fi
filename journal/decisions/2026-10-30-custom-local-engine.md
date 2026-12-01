# Custom local game engine

## Decision

Cof-Ai's canonical game runtime is a small custom Python/Tkinter engine in `game/custom_engine/`, not Godot.

## Why

The intended experience is a local, developer-owned wrapper with no browser and no separate engine installation. Python/Tkinter is already available in the project environment, while Godot was neither requested as the final runtime nor installed on the machine.

## Consequences

- `levels.py` holds declarative geometry; `physics.py` holds deterministic movement and collision; `main.py` only owns Tkinter rendering, input, and local save wiring.
- The engine has no third-party runtime dependency and saves only under `%APPDATA%\CofAi`.
- The original generated player sheet is shared as a local asset. The older `game/godot/` directory remains an archived prototype and is not launched by `scripts/dev.cmd`.
- Headless route simulation and a Tkinter smoke test are required after changes to movement, levels, or sprite loading.
