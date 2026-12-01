# Interactive role workflow

In an isolated disposable workspace, the real Rust role backend and local ACP fixture were exercised through a Windows pseudo-terminal. The flow created an engineer template copy, edited its mission, started a fixture session with `/New Agent ... --role`, showed the customized instructions staged without sending, and applied them explicitly. The fixture requested a simulated permission decision; denial was reported, and `/role status` showed the role submission and unchanged `ask` command policy. The hub exited and the test role and workspace were removed.

This checks the interactive workflow with a fixture. It does not demonstrate authenticated model behavior, role adherence or a tmux-controlled session.

Follow-up: `/role discard` now requires selection of the session that owns the staged role, matching `/role review` and `/role apply`. A two-session regression checks that trying to discard from the other session preserves the draft; discarding from the owner works. The role suite passed eight tests with the real Rust backend configured, and the hub terminal suite passed 82.
