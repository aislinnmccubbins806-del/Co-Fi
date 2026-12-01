# Workflow cleanup visibility and release regression

The workflow controller now reports unconfirmed temporary-session cleanup after a running workflow finishes. It preserves the completed result, queues a separate sanitized warning for the owner, and does not retry the operation. See [allocation and cleanup evidence](2026-11-10-workflow-allocation.md).

Full Python suite: 644 tests, 643 passed and one skipped in 190.925 seconds. Enabled real Rust command/provider/pixel backends, installed OpenCode, Craft, Blender and YouTube local integrations. The skipped check requires directory-symlink privileges unavailable here. Log: `.tools/workflow-release-regression.log`. PowerShell wrapped unittest's stderr summary as a NativeCommandError record, but Python exited zero and unittest reported `OK (skipped=1)`.

Complete Rust suite: 128 passed, one normal-profile credential test ignored. Command: `cargo test --locked --offline -j 1 --manifest-path agent-cli/rust-command-core/Cargo.toml --quiet`, using `.tools/cofai-rust-target`. The full run exited zero. Rust junction containment tests passed; they do not replace the skipped Python directory-symlink case. Builds/tests were kept sequential after prior Windows paging exhaustion.

No authenticated model or account calls were made. These checks do not establish live provider vision, callback compliance, Google consent/upload/publication, visual correctness, cross-platform support or the cause of earlier Windows resource exhaustion. The unchanged custom game retains its prior thirteen-test result; it was not independently rerun in this continuation.

## Updated installed package

Wheel: `.tools/clean-cli-install-raqh1rdw/wheels/cof_ai_companion-0.1.0-py3-none-win_amd64.whl`. Install report: `.tools/clean-cli-install-raqh1rdw/report.json`. All seventeen fresh-install checks passed; all seven native binary hashes and twelve manual hashes matched the build inputs. The packaged workflow controller was additionally compared byte-for-byte with current source. This supersedes `natyj53y` for the cleanup-warning change. Installed game smoke/workflow checks passed as part of installation, separately from the unchanged game's prior unit suite.

Actual installed tmux verification passed using `--rust-provider --api --installed-python .tools/clean-cli-install-raqh1rdw/checkout/.venv/Scripts/python.exe`: provider-free manual, Caffie template/model/first task, API setup/configuration/preview/discard, bounded helper workflow, setup cancellation, quit, session removal and temporary-project cleanup. No source or native binaries were copied into the terminal workspace. Earlier combined image checks are documented in `2026-11-10-investigation-wheel.md`; they were not rerun in this final packaging check.

The first terminal attempt timed out with only a partial next command visible after closing the API helper. The harness had not waited for close completion. Added an explicit `Closed api-check` acknowledgement before entering the API request; the subsequent full run passed. This establishes a reliable verifier sequence, not a diagnosis of all possible rapid-input behavior in the terminal.
