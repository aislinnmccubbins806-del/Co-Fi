# Getting started

Inside Cof-Ai, `/manual` lists the bundled guides. Start with `/manual getting-started` or `/manual cli-reference`; Page Up/Down scrolls. Reading a manual does not require a provider or make a model request. `/help` remains the short command reference.

## Requirements

Cof-Ai's core covers terminal setup, roles, session management, permissions, workflows, local project/quest tools and the custom game. You can open the hub, read `/manual`, select a workspace and inspect local setup without connecting an account. Live AI replies require a configured provider; Cof-Ai does not supply a model itself.

Provider-specific features, Blender/Craft/CapCut automation, remote API accounts and YouTube are optional integrations with separate setup and verification. An unavailable integration does not prevent using the core. Detection alone does not mean an integration is operational; see the relevant manual before using it.

- Windows and Python 3.10 or newer for the terminal hub; the desktop game also needs Tkinter. The repository launcher uses `python` on PATH or the project's virtual environment.
- Installed provider CLIs and any accounts they require for live agent sessions. Provider availability is independent of Cof-Ai.
- Native Windows wheels bundle the Rust services used by roles, `/run`, command permissions and transport; users of those wheels do not need Cargo. Source builds need Rust and Cargo to build those services. The basic hub and game can start without the command backend, with its features unavailable.

The CLI uses only Python's standard library at runtime. The optional `test` extra installs JSON Schema validation for development checks.

## Start the hub

From the repository root in PowerShell, run:

```powershell
.\cof-ai.cmd
```

Use `cof-ai --help` for launcher options after installing the one-word command. From the source folder, use `.\cof-ai.cmd --help`. `cof-ai --workspace "C:\path\to\project"` selects a workspace; `cof-ai --workspace .\project` resolves from the folder where you run it. The original positional form, `cof-ai "C:\path\to\project"`, remains supported. Add `--game` to either form to launch the game. Unknown options, duplicate workspace/game arguments and missing directories produce an error with exit code 2 without launching an agent.

The source launcher does not require installing the package or test dependencies. For the game, run `.\cof-ai.cmd --game`. To use `cof-ai` from other folders, install the launcher as described in the README, then open a new terminal in the project you want to use. Enter `/doctor` for a local setup summary; it does not start a provider or verify login.

For an editable CLI installation and development tests, create a virtual environment and run its Python directly; activation is optional:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".\agent-cli[test]"
```

Installing the package and test extra may need network access for build and test dependencies. The extra is not needed to launch the hub from the repository.

For an offline installation smoke test using your existing Python and setuptools build tooling, run `python scripts/verify-clean-cli-install.py --run`. It copies the CLI source and shared resources into `.tools`, builds an editable wheel locally, creates a fresh virtual environment, installs without downloads, and exercises both entrypoints plus the companion sweep/quest workflow. The fixture and its report are retained under `.tools/clean-cli-install-*`. It does not install providers, build Rust, test the game, modify your PATH or certify a standalone wheel distribution. Cof-Ai's supported installation remains the checkout/editable layout with its companion resources and separately built Rust binaries.

The one-word launcher uses a small PowerShell helper alongside its command shim. If you move the Cof-Ai installation, rerun the installer so the shortcut points to the new location. Local Windows tests exercise installation paths containing Unicode, `%` and `!` and workspaces containing spaces. A Windows pseudo-terminal also opened the actual hub from an installation path containing all three and accepted commands; other terminal and path configurations may behave differently.

After a launcher update, rerun `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-cof-ai-command.ps1` to refresh an existing one-word shortcut. The current shortcut and project launcher turn off Command Prompt delayed expansion within their own batch files, so `!` in tested paths is retained even when the calling shell has delayed expansion enabled.

The Windows launcher uses the project's `.venv\Scripts\python.exe` when it exists, including for the game. Without that environment it falls back to `python` on PATH. The virtual environment can be created by `scripts\setup.cmd`; it does not need to be activated before launching.

## Build the command and role backend

From the repository root, with Cargo available on `PATH`, run:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\build-rust-backend.ps1
```

The build may download locked dependencies and writes the backend under `.tools\cofai-rust-target`. Open the hub, enter `/providers`, then start only the sessions you want, for example `/agent new kiro reviewer`. Enter `/help` for controls. Agent command callbacks are off by default; see the [CLI reference](cli-reference.md) and [user guide](user-guide.md) before opting in. A writable input pipe is an experimental per-session option, not a full terminal emulator.

To run the CLI test suite twice, use `scripts\test-all.cmd`. When the release backend exists, the script automatically includes Rust-backed integration tests; otherwise it reports that those tests are skipped. These checks do not establish live provider compatibility.

## First project sweep

In the game, open Workbench with `D`, enter a local project folder, and press `S` to initialize and sweep. Alternatively, use the `companion` commands in the CLI reference. Initialization writes only to the current user's app data. The sweep reads conventional task files and Git metadata and proposes a single quest. It does not write to the selected project.

See [CLI reference](cli-reference.md) for terminal use or [troubleshooting](troubleshooting.md) for setup issues.

