# Familiar launcher options and caller-relative workspaces

The Windows launcher previously treated `--help` and `--workspace` as directory names, ignored extra arguments, and resolved relative workspaces after changing to its installation folder. Added `--help`/`-h`/`/?`, explicit `--workspace PATH`, validation for duplicate/unknown/missing arguments, and existing-directory checks. Original positional workspace and game forms remain available. Relative paths are now resolved before changing directories.

Argument shifting preserves `%0` so installation-relative Python/module lookup remains correct. Batch files retain CRLF, with `.gitattributes` recording that requirement. Early test failures during implementation caught both the shifted-script-path mistake and cmd label parsing with LF; these were corrected before the final runs.

Four source-launcher tests passed, including no-Python help/errors, relative paths, game option ordering, venv selection and missing directories. The installed-shim test passed its matrix of ordinary/Unicode/percent/exclamation installation paths, explicit and positional workspace forms, game launch and exit propagation. It installs into disposable profile locations and does not change the user's PATH.

An actual Windows pseudo-terminal then launched `.\cof-ai.cmd --workspace .`, displayed the real hub, answered `/workspace` with the repository directory, and accepted `/quit`. No provider was started. This is a real console launcher check, separate from the existing tmux checks, and does not claim a clean-machine installer certification.
