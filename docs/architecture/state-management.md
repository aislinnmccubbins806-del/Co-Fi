# State management

The CLI owns `config.json`, `project-state.json`, and `quest.json` under the platform-specific app-data directory. Writes use a temporary sibling file, flush, and atomic replace. A workspace's state directory is derived from the canonical path, so the CLI does not write into the scanned project.

The game uses a versioned JSON save in `user://companion-save-v1.json`. Invalid or unknown save versions are ignored. Quest status is never inferred from reaching a game goal.

