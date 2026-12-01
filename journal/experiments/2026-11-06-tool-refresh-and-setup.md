# Stale tool refresh and guided setup regressions

New tests reproduced three bugs before the fixes:

- Closing a helper removed its registry entry and grants but left its API function definition advertised to the parent.
- A queued refresh used a display-name lookup before stale identities were removed, allowing it to configure a replacement parent with the same name. Rust authority was still identity-bound, but the replacement's definitions could be changed incorrectly.
- Closing an agent partway through guided setup left the setup object targeting the closed session, blocking further setup until manual cancellation.

Tool polling now prunes stale identities first, queues affected parents for definition refresh, and configures only the exact live parent object when ready. Busy parents retain their in-flight request snapshot; removed helpers remain unavailable, and definitions update when the parent is ready. Closing the setup's exact session cancels that setup; closing another session preserves it.

The two original tool regressions and the guided setup regression failed before implementation and passed afterward. Added a busy-parent regression to verify deferred refresh. Existing real Rust agent-tool integration tests passed (five tests). The tmux verifier now closes an agent during setup, starts another setup and checks that no model prompt was sent by those actions.

No paid or authenticated model calls were made. Tests use local fixtures and the existing Rust backend. These fixes do not explain or claim to resolve the earlier WinError 1450.

Final validation: Python suite ran 562 tests successfully (25 skipped). Real tmux startup, Caffie onboarding, API preset/configuration/preview, bounded helper workflow, closing during setup, fresh setup afterward, quitting and temporary-session cleanup all passed with `python scripts/verify-tmux-startup.py --api`.
