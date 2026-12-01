# Cleanup fault testing

The initial broad Python regression run passed 554 tests with 25 skips. Inspection and new fault-injection tests then reproduced gaps outside that coverage:

1. Failure to start either session worker left a registered session permanently starting. The manager now invalidates/removes it and attempts coordinator/adapter cleanup synchronously, preserving the original start error. This path does not need another worker thread. A test starts a real event-reader thread, fails the second worker, makes adapter cleanup fail too, and checks reader exit and preservation of the original error.
2. Provider close exceptions removed the manager session but skipped UI cleanup. Named closing now finishes clearing display/draft/request/session state and reports cleanup failure with process exit explicitly unconfirmed. Failed user-command cleanup also no longer prevents provider close from being attempted.
3. Caffie's context registry retained closed session/adapter objects. Explicit close now removes its entry; polling removes stale identity entries after manager-level closure; controller shutdown clears the registry.

The first two regressions were observed failing before implementation, then passing after it. A separate regression checks Caffie registry cleanup on manager-level close. No claim is made that these caused the earlier WinError 1450.

Two installed Codex/OpenCode lifecycle cycles through the Rust transport passed after the changes: isolated prompts, reviewed sharing, saved-name restore and a further response. Each ended with 159 host handles and one Python thread. Report: `.tools/provider-lifecycle-cleanup-report.json`. Responses were simulated locally; no authenticated model calls or paid Claude tests were run.

Final validation: the expanded Python suite ran 558 tests successfully (25 skipped). `cargo test --locked --manifest-path agent-cli/rust-command-core/Cargo.toml --quiet` also passed, with one environment-dependent test ignored. Existing cancellation-race, stale approval, review panel and transport tests were included in these suites.
