# New-agent command guidance

Entering `/agent new` or `/New Agent` without a provider previously produced a generic unknown-command error. The hub now explains the required provider argument and points to `/providers`, without starting a session. The hub terminal suite passed 98 tests, including both spellings.

The workspace-local tmux and requested Freebuff executable were still absent when checked. This change does not replace either real integration test.

The missing-provider guidance was shortened so both `/providers` and the command form fit in a 40-column terminal. The hub terminal suite passed 98 tests, including the rendered narrow-screen message. A fresh read-only WSL check reported that WSL is not installed, so it cannot provide an alternate tmux session in this environment.

Follow-up: instead of only showing an error, `/agent new` and `/New Agent` with no provider now display available provider names, protocols and file status, plus the explicit command needed to choose one. The list does not launch a provider or verify login or compatibility. Tests cover detected and missing files, no providers, both spellings and 40-column rendering; the hub terminal suite passed 98 tests. A Windows pseudo-terminal displayed the real local choices without starting a provider.

After the choice-list change, the hub integration suite passed 12 tests with the Rust provider service configured. The installed Codex/OpenCode mixed-provider loopback also passed in both directions through the Rust transport using local model simulators. The user was asked to retry the project-local tmux installer from normal PowerShell; real tmux behavior is still unverified.
