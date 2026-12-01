# Simultaneous session command approvals

Added a hub integration test with two local ACP provider processes issuing overlapping terminal-create requests with the same provider request ID. Each request received its own review handle. A decision from the wrong selected session was rejected; denying the first prevented its marker file, and approving the second ran only its own command. The sessions' Rust audits recorded their separate decisions.

All 16 ACP terminal integration tests passed with the Windows Rust command backend. The new overlapping-request test also passed with the experimental Rust provider transport enabled. These fixtures do not establish installed-provider behavior or a tmux session.
