# Role routing recheck

Repeated the installed Codex two-session role loopback through both the Python provider transport and the experimental Rust transport selected in the hub. In each run the local model simulator received the reviewed custom role only in the selected session, and both Cof-Ai command policies remained `ask` despite the role's `automatic` recommendation. This used disposable workspaces and dummy credentials, not an authenticated model.

Added a terminal regression for pending event backlogs: neither `/role apply` nor `/send-share` starts a turn while older session activity remains queued, and both staged drafts survive for an explicit retry. The terminal suite passed 75 tests.
