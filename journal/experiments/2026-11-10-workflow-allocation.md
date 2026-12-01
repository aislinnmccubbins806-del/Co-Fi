# Workflow worker allocation cleanup

A bounded follow-up review found that `/tool call` and `/workflow run` granted a synthetic caller permission before allocating a worker, but only the worker released it. Thread allocation or start failure left the grant behind. An additional regression confirmed that failed `run_end` also skipped synthetic-session closure.

The controller now attempts synthetic-session closure when worker construction/start fails, clears the unusable worker reference and preserves the original exception even if cleanup fails. Unconfirmed cleanup is exposed in workflow status. Worker shutdown attempts `run_end` and `session_close` independently. No operation is automatically retried.

Both regression tests failed before the fix (nine failing cases) and passed afterward. They cover both command forms, constructor/start failures, cleanup errors, original exception identity and run-end failure. Eight agent-tool integration tests passed with the real Rust backend enabled.

The same review confirmed that earlier shutdown-logging and accepted-submission concerns are already addressed by dedicated implementations and tests. This fix does not prove the cause of historical Windows resource exhaustion, nor guarantee cleanup if the backend itself is unavailable.

The initial image-investigation wheel at `.tools/clean-cli-install-izfbngqy` predates this additional fix. The refreshed wheel in `.tools/clean-cli-install-natyj53y/wheels` includes it: seventeen clean-install checks passed, seven native binary hashes and twelve manual hashes matched, and the packaged `agent_tools.py` was separately compared byte-for-byte against the fixed source. Four shutdown and four accepted-submission tests also passed during this follow-up.

Installed tmux subsequently passed API configuration/preview, the bounded helper workflow, native image comparison/report review, ACP/Codex image routing and full shutdown/cleanup. See [installed package evidence](2026-11-10-investigation-wheel.md).

## Cleanup outcome visibility follow-up

Inspection found that a failed synthetic-session close after a running workflow still disappeared behind the completion result. Added a regression that first failed, then passed after the controller began queuing a separate cleanup warning after the original result. The warning preserves owner routing, avoids raw exception details and does not retry a helper or cleanup operation. It is displayed by the existing workflow activity path and becomes the latest workflow status. Three allocation/cleanup tests and eight Rust-backed agent-tool integration tests passed. The previously built `natyj53y` wheel predates this visibility change.

Full-suite and updated `raqh1rdw` package verification subsequently passed; see [release regression](2026-11-10-workflow-release-regression.md).
