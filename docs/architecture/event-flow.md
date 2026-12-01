# Event flow

1. User selects a workspace in the local custom game home screen.
2. The custom game calls `companion init`, `sweep`, and `next-quest` as separate child processes with fixed argument arrays.
3. CLI reads the configured checklist files and asks Git for bounded read-only metadata. It writes normalized JSON only in per-user app data.
4. CLI returns one JSON object on stdout. The custom game presents summary, evidence, and quest.
5. User explicitly accepts, completes, or skips the quest in the UI; a blocked state is available through the CLI.
6. Game progress is saved separately under `%APPDATA%\\CofAi`.

