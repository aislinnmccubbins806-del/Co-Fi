# Godot desktop game

Open `project.godot` with Godot 4.x. The starter app is a native local UI with a small placeholder meadow level.

The bridge starts the installed `companion` executable with a fixed list of arguments. Set `COMPANION_CLI` to an absolute executable path when it is not on the process `PATH`. The workspace is selected in the app or prefilled with `COMPANION_WORKSPACE`. The Godot game does not launch external coding-agent CLIs.

Game progress is saved in Godot's `user://companion-save-v1.json`. The selected project and quest state remain owned by the Python CLI.

