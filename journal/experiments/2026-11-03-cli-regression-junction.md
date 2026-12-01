# CLI regression and Windows junction check

Ran the full Python suite after the recent queue, approval, role and command changes with both Rust backends, isolated installed OpenCode startup and the Rust pixel-art adapter configured. It ran 367 tests with no failures and one skipped directory-symlink test because symlink creation was unavailable. The full offline Rust suite passed; its optional installed OpenCode test was not enabled in that Rust run.

Added and separately ran a Windows directory-junction test for the Python command proposal validator. It creates a junction pointing outside the temporary workspace, verifies the proposal is rejected, and removes only the junction itself. This passed, but a junction check does not replace the skipped symlink case. No authenticated provider or tmux session was tested.
