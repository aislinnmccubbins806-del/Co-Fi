# Troubleshooting

- **The game does not start:** run `python -m game.custom_engine.main` from the repository root with a standard Windows Python installation that includes Tkinter.
- **Workspace path cannot be accessed:** use an existing local directory and check that your user account can read it.
- **No tasks found:** create a root-level `TODO.md` or `TASKS.md` containing Markdown unchecked items such as `- [ ] Describe one task`.
- **Git signals are zero:** the sweep continues without them when Git is missing, the folder is not a repository, or the bounded command fails.
- **Quest state is missing:** initialize that workspace first and run a sweep before requesting a quest.
- **Save is not loaded:** the game ignores malformed or unsupported save data; game saves are local at `%APPDATA%\CofAi\custom-engine-save.json`.

## Windows profile diagnostics

For an automatically detected Kiro, `/provider home kiro` checks whether Windows can resolve the profile folder and reports a failure code without printing the returned path. `python scripts\probe-kiro-startup.py --engine v1` includes the same check and sends no model prompt. A failed Windows lookup may be relevant to Kiro's `home directory not found` error; it is not proof of the exact cause, and setting `KIRO_HOME` may not repair an operating-system profile problem. Compare the result with the user's normal terminal or consult the system administrator for the environment.

## Local setup check

In the hub, enter `/doctor` for a local snapshot of the selected workspace, provider transport, Rust command-backend file and detected provider files. When Rust provider transport is selected, it checks whether its service file exists. It also reports unreadable provider configuration, missing configured provider-home directories and unreadable home settings. For automatically detected Kiro it reports a failed Windows profile-folder lookup if one is observed. This does not launch providers, test their authentication or send a model prompt. Use `/providers` and `/provider home NAME` for more details.

## Windows profile-dependent provider checks

If `/doctor` reports an unavailable Windows profile lookup and Kiro says `home directory not found`, a `KIRO_HOME` override may not solve it. From the project folder in your normal PowerShell, run `python scripts/probe-kiro-startup.py --engine v1 --timeout 15`. This tests startup without a model prompt. Share only the bounded diagnostic output; do not supply account tokens or passwords. Detection, startup, a model answer and successful tool use are separate checks.

`python scripts/verify-youtube-local.py` checks local upload preparation and Windows credential encryption without contacting Google or uploading media. If credential encryption fails, OAuth readiness is not established. A successful normal-profile run still does not verify account consent, channel identity or publishing.
