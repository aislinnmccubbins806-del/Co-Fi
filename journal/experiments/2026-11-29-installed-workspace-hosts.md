# Installed workspace-specific review hosts

The refreshed Windows wheel includes workspace-specific host tracking and Caffie's direct-launch guidance. All eighteen build/install report checks passed using `python scripts/verify-clean-cli-install.py --run --with-rust --wheel --blender`.

The installed regression starts a real console host for workspace A, switches through `/workspace` to B and starts a distinct host, verifies both remain alive, returns to A and verifies its existing PID is selected without a third process. Both queues are empty; no provider runs. The check terminates only its two owned test hosts before continuing queue/status tests. Installed Blender approval/denial/creation and the game companion workflow also passed.

Current wheel: `.tools/clean-cli-install-0sgytd4u/wheels/cof_ai_companion-0.1.0-py3-none-win_amd64.whl`.

SHA256: `26b9d5975748bb235604fee8f9217f69d103d660d0e96d794ca65a17e1725900`.

Report: `.tools/clean-cli-install-0sgytd4u/report.json`.

This supersedes `_aa1x0z2`. The earlier November 29 tmux handoff test remains evidence for its tested build; it was not repeated for this package. The changed host-selection behavior has ten focused source tests and this real installed multi-console regression. No unknown real request was retried. The full goal remains incomplete.
