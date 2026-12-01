# Role draft preservation

Preparing a role previously cleared any existing staged role before the new lookup, so a second preparation or a failed lookup could silently discard the reviewed instructions. A staged draft now remains intact until the user explicitly applies or discards it. Starting or resuming another session with `--role` is rejected before starting while a draft exists.

Local role tests verified that a second prepare, new agent and resume leave the first draft untouched and do not send instructions or start another agent. The role tests with the Windows Rust backend and the resume-with-terminal integration test passed.

The installed OpenCode executable was also rechecked through the experimental Rust provider service with the local simulator: separate sessions, reviewed sharing, explicit denial of a temporary write, cancellation followed by another turn, and resume without an automatic prompt all passed. No authenticated service was contacted.
