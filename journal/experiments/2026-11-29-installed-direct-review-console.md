# Installed direct review console

Built and installed the current standalone Windows wheel in a fresh offline venv using `python scripts/verify-clean-cli-install.py --run --with-rust --wheel --blender`. The report contains eighteen successful checks including the wheel build. Installed verification coverage now starts the production review host in its own Windows console against an empty queue, confirms it remains live, prevents a duplicate start from the same Hub, and terminates only that owned test process before queue-only checks proceed. No provider approval or model call occurs in this test.

Artifact: `.tools/clean-cli-install-_aa1x0z2/wheels/cof_ai_companion-0.1.0-py3-none-win_amd64.whl`.

SHA256: `a1b5de4c1867010317a4bb29b513e292f8ceea53be9b4e84148d498ae026f3d4`.

Installation report: `.tools/clean-cli-install-_aa1x0z2/report.json`. The installed interpreter is under the same directory at `checkout/.venv/Scripts/python.exe`.

Ran `scripts/verify-tmux-startup.py --rust-provider --verification-handoff --installed-python .tools/clean-cli-install-_aa1x0z2/checkout/.venv/Scripts/python.exe`. It passed installed preflight without source/native copies, fresh tmux startup, queued request discovery, denial, explicit approval of a local fake probe, report collection, Caffie context/model/first-task sequencing, setup cancellation, shutdown, session removal and temporary-directory cleanup. Exit code zero.

This supersedes the November 17 wheel for `/verify start`. The full-suite baseline remains November 17; nine focused source handoff tests and these installed checks cover the new frontend launch behavior. The real unresolved Kiro claim was not retried. Normal-profile/account verification, CapCut implementation and human visual review remain open.
