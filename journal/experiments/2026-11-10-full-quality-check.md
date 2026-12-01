# Full CLI quality check after image and shutdown changes

The integration-enabled Python suite completed with exit code zero: 605 tests ran in 131.581 seconds, 600 passed and five skipped. Enabled COFAI_RUST_BACKEND_TEST, COFAI_RUST_PROVIDER_TEST, COFAI_PIXEL_ART_TEST and COFAI_CRAFT_TEST using the project release binaries. This exercises local native helpers and provider fixtures, not authenticated model access.

Skipped coverage:
- Installed Blender integration: opt-in not enabled in the full run.
- Installed OpenCode sequential and concurrent startup: executable not configured for this run (two tests).
- Local YouTube preparation: opt-in not enabled in the full run. Subsequently enabled COFAI_YOUTUBE_TEST and its one test passed without network calls.
- Directory symlink containment: creation unavailable in this environment. A focused command-request run confirmed the skip reason; directory junction containment passed.

The complete offline locked Rust suite passed 115 tests and ignored one normal-profile Windows DPAPI roundtrip. That credential-encryption requirement remains unresolved in this restricted environment. Rust runner junction tests passed. No paid model, Google account, publication or authenticated vision test was performed.

This run includes the PNG/JPEG packager, Codex image mapping and shutdown failure cleanup changes. The preceding real tmux run covered image submission, layouts, review/denial and clean exit; see the shutdown record. These results strengthen the release evidence but do not complete installed-provider callbacks, live restoration/cancellation, clean-machine setup, remaining creative adapters or visual review.
