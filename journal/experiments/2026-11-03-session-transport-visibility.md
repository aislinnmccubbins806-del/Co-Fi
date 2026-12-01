# Session transport visibility

`/transport` now lists the transport assigned to each live session alongside the selection for new sessions. Closing a session removes its entry. Mixed-session terminal and integration tests passed and verify changing the selection does not replace existing transports.

The installed Codex executable passed the reviewed-role and two-session isolation check with the experimental Rust provider service selected through `/transport`, using a local model simulator and dummy credentials. It does not establish authenticated behavior or model adherence. tmux remains unavailable in the restricted environment.
