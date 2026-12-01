# Configuration

The CLI accepts `--workspace` on every command that targets a project. If omitted, the current directory is canonicalized and used. `companion init` creates workspace-specific config in the OS user app-data folder, never inside the project.

The game reads `COMPANION_CLI` as the executable to launch and `COMPANION_WORKSPACE` as the initial folder path. These are optional environment variables; defaults are `companion` on `PATH` and an empty workspace field. The app requires no API key or `.env` file.

Game progress is stored under `%APPDATA%\CofAi\custom-engine-save.json`, including the selected character, furthest campaign level, and coin total. It never writes into the selected project workspace.

