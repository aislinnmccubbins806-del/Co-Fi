# Game runtime

`custom_engine/` is Cof-Ai's canonical local desktop game. It is a deliberately small Python/Tkinter engine with its own rendering loop, input handling, collision system, save file, and level data. It has no browser or third-party runtime dependency.

Run it from the repository root with `python -m game.custom_engine.main` or `scripts\dev.cmd` on Windows.

`godot/` is retained only as an earlier prototype and asset history; it is not required or launched by the project. Rust, C++, and Java remain optional extension points.

