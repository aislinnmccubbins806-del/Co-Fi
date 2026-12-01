# System overview

```text
Local project --read-only sweep--> companion CLI --JSON--> custom desktop game
                                      |                         |
                               per-user app data          local game save

User <--> Windows terminal hub <--> explicitly started provider CLI
                |                             |
                |                      provider-owned services/tools
                v
        Rust command and role backend (optional for basic hub)
```

The `companion` sweep inspects conventional task files (`TODO.md`, `TASKS.md`) and bounded Git summary/history metadata. It stores configuration, sweep output and quest state in per-user application data keyed by the canonical workspace path. The custom Tkinter game can call the companion CLI with argument arrays and read JSON results. Its Agent Deck also offers a Windows button to request a separate Cof-Ai hub window.

The Windows terminal hub manages independent provider processes, a shared composer, request review and explicitly directed context sharing. Provider processes may contact external services and use tools under their own permissions. On Windows, the Rust backend provides workspace-local role persistence and the command-policy and execution path; ACP terminal callbacks and writable input pipes require explicit session opt-in. An experimental Rust provider transport is selectable for new sessions, while Python remains the default transport and terminal frontend. The Rust pixel-art adapter is optional.

The game is a local custom desktop engine; a browser, web server, or third-party game engine is not required. The basic hub can start without a Rust build, but provider availability, accounts, and model access depend on the installed CLIs. See [security and privacy](security-and-privacy.md), the [user guide](../manual/user-guide.md), and the [roadmap](../idea/feature-roadmap.md) for boundaries and unfinished verification.
