# Full regression after installed verification handoff

Revalidated the existing real Kiro request before testing: `28992-1794444533184251200` remains pending. It was not executed, claimed or duplicated.

The full Python suite passed 651 tests total: 650 passed and one directory-symlink check skipped because the required platform capability is unavailable. Runtime was 168.194 seconds. Enabled the Rust command/provider/pixel-art backends, installed OpenCode startup, Craft, Blender and local YouTube integration coverage. Log: `.tools/verification-host-regression-2026-11-17.log`. PowerShell wraps unittest's stderr summary as a NativeCommandError record; the Python process exited zero and unittest reported `OK (skipped=1)`.

The complete Rust suite passed 137 tests with one normal-profile credential test ignored. Ran `cargo test --locked --offline -j 1 --manifest-path agent-cli/rust-command-core/Cargo.toml --quiet` using `.tools/cofai-rust-target`; the process exited zero. The library accounted for 84 passes and one ignored test; executable/integration groups accounted for 53 further passes. Junction containment tests passed, but do not substitute for the unavailable Python directory-symlink test.

The current `g_dx91c9` wheel was already built from these application changes and passed seventeen installation checks plus installed tmux handoff verification. No application code changed in this regression turn, so no identical rebuild was performed. The source manual remains current for the helper. No real model/account request was made, and these local results do not establish normal-profile Kiro startup, account/tool permissions, CapCut control or visual correctness.
