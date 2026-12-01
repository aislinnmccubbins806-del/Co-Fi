# Installed wheel in real tmux

Added an explicit installed-interpreter mode to the standard Git Bash/tmux launcher using `COFAI_TMUX_INSTALLED_PYTHON`. The installed interpreter runs with `-I`, preventing inherited PYTHONPATH, user site packages or workspace modules from replacing the installed hub. A missing selected executable fails without falling back to another interpreter. The ordinary source-checkout launcher remains unchanged.

The tmux verifier accepts `--installed-python PATH`. It verifies package/native paths inside the selected environment, copies no CLI source/templates/native binaries into the temporary tmux workspace, and clears inherited provider-service selection. Fixtures remain local account-free subprocesses.

Passed command: `python scripts/verify-tmux-startup.py --installed-python .tools/clean-cli-install-787jbmnz/checkout/.venv/Scripts/python.exe --images --codex-images --layout`.

Observed actual tmux startup, guided Caffie context/model/first-task flow, four terminal dimensions, ordered exact single/comparison image delivery to ACP and Codex fixtures, rejection of missing image inputs without partial prompts, long review details at 40x12, no default approval, explicit denial, setup cancellation, normal quit, session removal and temporary-workspace cleanup. This used the native-enabled installed wheel from the prior release-install verification.

Three launcher tests passed after extending the argument-only fixture for installed interpreter selection, isolated import mode and missing-path refusal. An initial extension mistakenly invoked real winpty with the fake executable; the copied-script argv recorder was corrected. That fixture does not substitute for the real tmux run above.

No authenticated model calls, external publication or paid Claude access occurred. The test still uses this machine's existing Git Bash, winpty and project-local tmux runtime; clean-machine installation of those tools remains separate.
