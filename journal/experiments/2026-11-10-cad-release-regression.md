# Integrated creative regression and CAD release

Full Python suite: 632 tests in 234.803 seconds, 631 passed and one skipped. Verbose output is `.tools/creative-regression-final.log`. The skip is `test_command_request.CommandRequestTests.test_symlink_cannot_redirect_outside_workspace` because directory symlinks are unavailable. Native command/provider/pixel-art paths, installed OpenCode, Craft, Blender and local YouTube preparation were enabled. Unlike the earlier run, the pixel-art environment path was correct and those tests ran in the broad suite.

The first full Rust run failed the oversized/stalled loopback-response test. Its assertion did not record the actual error, so the precise failure cause was not established. A focused rerun with improved error reporting passed. The test combined a short timeout assertion with a response-size assertion; it now gives the oversized-body case five seconds to reach the byte limit while keeping the stalled case's one-second timeout. Production transport behavior and limits are unchanged.

The subsequent full Rust compilation failed with Windows paging-file exhaustion (OS error 1455) while other verification was active. After those jobs finished, `cargo test --locked --offline -j 1 --manifest-path agent-cli/rust-command-core/Cargo.toml --quiet` passed 124 tests with one explicitly ignored normal-profile credential test. No system paging-file settings were changed. This does not establish the cause of earlier WinError 1450 reports.

Refreshed wheel: `.tools/clean-cli-install-7bip7g_0/wheels/cof_ai_companion-0.1.0-py3-none-win_amd64.whl`. All 16 fresh-install checks passed; seven native SHA-256 matches are recorded in `report.json`. The wheel includes CADCraft. The later API changes affect test code only.

Installed tmux command: `python scripts/verify-tmux-startup.py --installed-python .tools/clean-cli-install-7bip7g_0/checkout/.venv/Scripts/python.exe --rust-provider --cadcraft`. Passed installed preflight, guided Caffie fixture setup, native geometry/text creation, denied/approved DXF save with label check, SVG/PNG export and local inspection, helper close, setup cancellation, quit, session removal and temporary-project cleanup. No source/native services were copied into the terminal workspace and no model account was called.

These results cover local integrations and installed execution, not authenticated model behavior, visual precision, all clean-machine prerequisites or completion of the remaining suite adapters and original release checklist.
