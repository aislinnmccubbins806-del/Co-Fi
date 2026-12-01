# Cof-Ai

Cof-Ai is a local developer companion with a terminal hub for coding-agent sessions, a project sweep and quest planner, and a small pixel platformer. The hub connects to compatible locally installed provider CLIs; those providers may require their own accounts and network access. The game and project sweep run locally without an external game engine.

## Current status

The CLI supports local initialization, read-only sweeps, quest state, and JSON export. A preview Windows terminal hub provides independent provider sessions, a shared composer, approvals and explicit context sharing. Installed-provider conversations still need live verification. The custom desktop engine includes a five-route platforming campaign with three selectable player sprites.

## Requirements

- Python 3.10 or newer with Tkinter (included with the standard Windows installer)

The basic CLI and custom game use Python's standard library at runtime. The Windows Rust backend is required for agent roles, command permissions, `/run`, and the opt-in terminal callbacks; building it requires Rust/Cargo and may download locked dependencies. Provider CLIs and their accounts are separate. The optional test extra uses `jsonschema` to verify the shared contracts.

## Quick start

From the repository root, create an isolated Python environment and install the CLI with its optional schema-validation test dependency:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".\agent-cli[test]"
```

Initialize the companion for a project you want to inspect, then run a sweep:

```powershell
companion init --workspace "C:\path\to\your\project"
companion sweep --workspace "C:\path\to\your\project"
companion next-quest --workspace "C:\path\to\your\project"
companion export --workspace "C:\path\to\your\project"
```

The sweep reads a small set of conventional task files and Git metadata. It does not change source files. Companion metadata and generated state are kept in your per-user application data folder, separate from the selected workspace. Review the `companion status --workspace ...` and `companion export --workspace ...` output to see the evidence and recommendation.

`companion providers` only checks whether known coding-agent CLI commands are on `PATH`; it never runs them. `companion handoff` prints a small context bundle for you to review and copy manually. It does not send data or launch an external CLI.

Run `.\cof-ai.cmd` on Windows to launch the terminal hub, then enter `/help` for commands. Run `.\cof-ai.cmd --game` or `scripts\dev.cmd` for the game. In the game, choose a character, collect coins, and reach each lantern gate; `N` or Enter advances after a gate. On Windows, `scripts/setup.cmd` installs the CLI and its test extra; `scripts/test-all.cmd` runs the CLI checks twice and automatically enables checks for locally built Rust command, provider-service and pixel-art executables. It reports unavailable artifacts as skipped. Installed OpenCode startup checks are opt-in via `COFAI_OPENCODE_TEST`; they use a temporary profile and send no model prompt.

In the hub, `/agent new PROVIDER NAME` starts a session, Left and Right switch recipients, `/inbox` summarizes activity, and `/requests` lists pending questions and permissions. `/models` and `/model MODEL_ID` expose model controls where the selected provider supports them. See the [CLI reference](docs/manual/cli-reference.md) and [live-provider verification procedure](docs/manual/provider-verification.md) for details and current limits.

For a one-word launcher, run `powershell -ExecutionPolicy Bypass -File .\scripts\install-cof-ai-command.ps1` once from the repository root. Open a new terminal and run `cof-ai` from any project folder. Cof-Ai uses that folder as the hub workspace. `cof-ai --game` opens the game with a freshly installed launcher.

Use `cof-ai --help` for launcher usage or `cof-ai --workspace "C:\path\to\project"` to select a project explicitly. Relative workspace paths resolve from your current folder. Inside the hub, `/New Agent` opens guided setup; `/agent new PROVIDER NAME` remains the direct form.

## Repository map

- `agent-cli/`: Python command-line companion
- `game/custom_engine/`: canonical local desktop game and UI
- `shared/schemas/`: JSON contracts shared by the CLI and game
- `docs/`: product, architecture, and user documentation
- `.kiro/`: implementation specs, steering, hooks, and workflows
- `journal/`: decisions and development notes
- `KIROWEEEN_PROJECT_PACKAGE_v1/`: original project specification and visual references

## Safety

The companion sweep does not write to the project it scans; its state is stored in per-user application data. Agent sessions launched through the hub have their own provider permissions and may read or change project files or use network services. Review their requests and the context you choose to share. Do not place secrets in task files or commit populated environment files.

See [Getting started](docs/manual/getting-started.md), [the user guide](docs/manual/user-guide.md), and [the developer guide](docs/manual/developer-guide.md).

