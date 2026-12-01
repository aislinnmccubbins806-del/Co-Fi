# Windows launcher interpreter

The launcher previously ignored the `.venv` created by `scripts/setup.cmd` and always required `python` on PATH. It now uses the project virtual environment when present for both the CLI and game, and falls back to PATH Python when it is absent. The installed one-line command delegates to this launcher and picks up the same behavior.

Two Windows subprocess tests passed: the real hub reached its expected noninteractive-console error with an empty PATH and a project virtual environment, and an isolated copied launcher reached a fixture module using PATH Python with no virtual environment. These are launcher checks, not a clean-machine installation or an interactive game test.

Follow-up: launched the actual `cof-ai.cmd` in a Windows pseudo-terminal, exercised `/help`, `/inbox`, `/back`, the malformed-role rejection and `/quit`, and observed no session start. A second pseudo-terminal launch with an empty PATH displayed the hub and exited cleanly. No provider was started. This is not the requested tmux-controlled session or a clean-machine test.

The tmux launcher's inner command now selects the same project virtual environment, with PATH Python as fallback. Three launcher tests passed, including a modified-script fixture that inspects the resulting arguments for both choices. The first version of the fixture inadvertently invoked real `winpty` with a pipe and failed; the revised fixture intercepts the final command. Actual winpty and tmux behavior for the new selection remains unverified.

Follow-up: real Git Bash and `winpty` launched the updated inner command successfully in a pseudo-terminal. A workspace containing spaces opened and exited cleanly. Its long path was clipped in the header, so `/workspace` with no arguments now displays the full path in the scrollable message area. The hub terminal suite passed 81 tests, and the command displayed the correct test path in the real pseudo-terminal. No provider or tmux session was started.

The header now shortens long workspace paths from the beginning with `...`, retaining the project end. Layout tests cover normal, narrow, plain-text and pixel-art headers; 82 hub terminal tests passed. `/workspace` remains available for the full path.
