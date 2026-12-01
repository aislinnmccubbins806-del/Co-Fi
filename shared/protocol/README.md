# Local game/CLI protocol

The Godot app starts the installed `companion` executable with argument arrays (never a shell command string). Commands exchange UTF-8 JSON over standard output; errors go to standard error and a nonzero process status. Workspace paths are separate arguments. The CLI is the authority for project and quest state. Game-only progress is stored by Godot under `user://`.

The game must display CLI errors as ordinary user-facing status text and must not retry mutating commands automatically.

