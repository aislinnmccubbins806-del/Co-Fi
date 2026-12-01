---
inclusion: always
---
# Architecture steering

- The dependency-free Python/Tkinter custom engine owns the local desktop game and UI.
- Python owns safe project scanning, quest planning, quest state, and JSON export.
- New agent orchestration, command execution and permission machinery belongs in the Rust backend. Python owns the terminal and game-facing interface; existing Python backend features may migrate incrementally. Do not claim an unfinished migration is complete.
- `shared/schemas/` defines the cross-component JSON contracts.
- No browser frontend, local web server, remote service, or network dependency in the core flow.
- The CLI is authoritative for project and quest state; the custom game owns only game progress.
- Rust is the intended backend for the new agent systems. C++ and Java remain optional.

