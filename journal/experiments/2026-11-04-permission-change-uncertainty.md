# Permission change reply uncertainty

The hub previously treated a missing or malformed reply to a command-policy change as an ordinary settings error. The Rust gate could already have applied the change, leaving the session running with a policy the user could not confirm.

The hub now stops the affected session and schedules its backend for disposal when a submitted change has an uncertain outcome or the reply does not confirm the requested mode. A definite backend rejection remains nonfatal. Settings requests now reject sessions that are not live rather than reporting that loading started.

A Windows integration test changes the real Rust backend to `automatic`, then injects a lost reply. It checks the warning, affected session error, observed backend process exit, and a second session remaining ready with `ask`. A separate real-backend test verifies a pending proposal causes a definite rejection, preserves `ask`, and leaves the session ready. All four hub user-command tests and 102 hub terminal tests passed. This is a local injected fault, not an installed-provider or tmux check.

The full CLI regression then passed 474 tests with one skip, using both locally built Rust services, the pixel-art adapter and isolated OpenCode startup. The OpenCode startup checks sent no model prompt.

Follow-up: a second injected-fault test substitutes `ask` in the reply after the real backend commits `automatic`. The session stops and the backend exits, with no retry; the independent session stays available. All five hub user-command tests passed. No production code changed in this follow-up.
