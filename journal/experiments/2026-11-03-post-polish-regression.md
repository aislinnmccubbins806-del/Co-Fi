# Post-polish regression

Ran the full Python CLI suite after the launcher, workspace display, setup diagnostics and staged-session boundary changes: 438 tests, no failures, one skip. The actual Rust command backend, Rust provider service, Rust pixel-art adapter and isolated installed OpenCode startup tests were enabled.

The complete Rust suite passed with locked dependencies in offline mode, including the process runner, permissions, provider service and pixel-art tests. These runs do not verify authenticated provider turns, an interactive tmux session or the cause of the previously intermittent Windows workspace cleanup failure.
