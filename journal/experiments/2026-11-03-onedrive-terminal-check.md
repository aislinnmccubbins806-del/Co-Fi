# OneDrive workspace terminal check

The isolated interactive fixture preview now accepts an optional existing `--workspace`, while keeping provider registration and app data in a temporary profile. Explicit user `/run` commands use the chosen workspace and normal operating-system permissions; the default remains a temporary workspace.

In a Windows pseudo-terminal, ran the preview against the actual Cof-Ai OneDrive project directory. A harmless `cmd.exe` echo and a Python working-directory check both exited zero; Python reported the expected project path. Started one fixture session with Python transport and another with experimental Rust transport, confirmed `/transport` identified each, and explicitly denied the second fixture's no-action approval. No authenticated model service was contacted. This was not a tmux test.
