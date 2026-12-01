# ACP permission withdrawal

The ACP adapter handled `$/cancel_request` for terminal callbacks but left ordinary provider permission requests actionable. It now revokes a withdrawn permission in the adapter, passes its exact object to the manager, and removes only the matching UI approval. The user sees a withdrawal notice. Answered and expired permission and terminal IDs are tracked with bounded hashes; if a cancellation could refer to an older retired request or a newer active request, the affected session stops rather than guessing. The tracker has a finite capacity and fails active cancellations closed after it is exhausted. Providers that reuse IDs before old cancellations are resolved may encounter this conservative failure.

Adapter tests cover permission withdrawal, permission and terminal ID reuse, retired cancellation, and capacity. Manager tests check identity and reject answers after withdrawal. Installed OpenCode simulated parallel approvals, cancellation and restoration passed with both provider transports; no authenticated service was contacted.

One ACP integration-suite run failed to remove its temporary workspace because Windows reported it in use. The suite passed on rerun, and the affected cancellation fixture passed eight focused repeats. The intermittent shutdown or file-lock condition remains unverified and should not be treated as fixed.

The subsequent full Python regression ran 411 tests with no failures and one skipped directory-symlink test, with both Rust backends, isolated OpenCode startup and pixel art enabled. This passing run does not establish the cause of the earlier cleanup failure.

Follow-up: a controlled test exposed a possible shutdown race when a Rust command backend was still starting. The hub now waits up to two seconds for in-flight startup cleanup and rechecks session state before opening a backend session. A stalled startup still cannot block shutdown indefinitely; it may clean up afterward. Controlled tests for both cases, 79 terminal tests and 17 real-backend ACP integration tests passed. The original intermittent Windows lock's cause remains unconfirmed.

An additional Windows integration test pauses startup after the real Rust backend process starts, closes the hub, and then releases startup. It checks that the backend process has exited before close returns, no backend session was opened, and the temporary workspace can be removed. The test passed in the suite and ten focused repeats. It exercises the identified race; it does not prove that race caused the earlier intermittent lock or cover startups that exceed the bounded shutdown wait.

The provider-cancelled terminal-create fixture was run 20 additional times in separate Python processes with the actual Rust backend; all passed and each temporary workspace was removed. This did not reproduce or identify the original intermittent lock, and does not prove the cleanup race is fixed.
