# Session names and the Rust command gate

The hub accepted printable Unicode names up to 80 characters, but the Rust command service's private protocol accepted only short ASCII identifiers. A session could start successfully while its Cof-Ai command permissions and terminal callbacks failed for a valid name containing spaces, Unicode, or more than 40 characters.

The trusted Python client now assigns unique short identifiers to case-folded display names for the lifetime of each backend process. The mapping is bounded and synchronized; Rust still owns authorization and command execution. Reopening a session does not inherit the prior session's permission state.

Real Rust backend tests cover long Unicode names with similar prefixes, a name resembling an internal identifier, distinct permission modes, case-insensitive duplicates, and close/reopen. A local ACP fixture with a long Unicode name exercises review and pipe input through the hub and actual Rust service. Installed-provider callbacks and tmux interaction remain unverified.

The full CLI regression suite passed: 471 tests, one skipped, with the locally built Rust services, pixel-art adapter and isolated OpenCode startup enabled. The startup check did not send a model prompt.

Additional hub-level verification used two similarly named long Unicode sessions and the real Windows Rust command backend. The selected session changed to `user-only`, executed a harmless user `/run`, and displayed its authorization in `/agent audit`; the second session still reported `ask` and did not receive the first session's output. Both hub user-command tests passed. This exercises the hub API and actual command runner, not a terminal driven through tmux.
