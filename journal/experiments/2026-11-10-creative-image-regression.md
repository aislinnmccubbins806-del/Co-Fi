# Regression after creative adapters and local image inspection

The current Python suite ran 627 tests in 171.041 seconds: 623 passed, four skipped, no failures. Verbose output is retained at `.tools/latest-regression.log`. This covers the added WordCraft/GridCraft adapters and image inspection along with existing hub behavior.

Command: `python -m unittest discover -s agent-cli/tests -v`, with `PYTHONPATH=agent-cli/src`, release command/provider service paths in `COFAI_RUST_BACKEND_TEST` and `COFAI_RUST_PROVIDER_TEST`, installed project-local OpenCode in `COFAI_OPENCODE_TEST`, and `COFAI_CRAFT_TEST=1`, `COFAI_BLENDER_TEST=1`, `COFAI_YOUTUBE_TEST=1`.

The launch command mistakenly referenced nonexistent `cofai-terminal-art.exe` for `COFAI_PIXEL_ART_TEST`; PowerShell continued with that variable unset. Three terminal-art integration tests therefore skipped. A separate `python -m unittest discover -s agent-cli/tests -p test_hub_pixel_art.py -v` with the correct `cofai-pixel-art.exe` passed all eight tests, including those three. Do not report the broad run itself as having only one skip.

The remaining skip is `test_command_request.CommandRequestTests.test_symlink_cannot_redirect_outside_workspace`: directory symlinks unavailable. Native Windows junction tests passed in the Rust suite; this does not substitute for the skipped directory-symlink case.

The offline Rust suite passed 121 tests with one ignored normal-user-profile credential test. Command: `cargo test --locked --offline --manifest-path agent-cli/rust-command-core/Cargo.toml --quiet`, using `.tools/cofai-rust-target`. All 13 custom-engine tests passed in 26.124 seconds with `PYTHONPATH=agent-cli/src;.`.

No paid model test or external publication was performed. Local protocol fixtures, installed OpenCode startup/restoration and disposable creative artifacts do not prove authenticated model permissions, model vision, visual artifact quality, normal-profile DPAPI, clean-machine installation or other platforms. Release wheels still need rebuilding for the recent adapter and image changes.
