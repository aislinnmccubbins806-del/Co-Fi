# Custom live crystal

The existing Rust pixel renderer can now supply a user-selected crystal to the live wide color header. Set `COFAI_CRYSTAL_ART` to a copied and edited sprite JSON before starting the hub. Relative paths use the workspace. The Python presentation layer validates the small fixed-size digit grid, sends it to Rust for rendering, verifies the returned frame, and caches it. Bad input reports a notice and falls back to built-in art.

Tests cover the real Rust renderer and hub loading, unsafe and oversized input, and fallback. Terminal/font compatibility and tmux testing remain open. The feature is opt-in and does not enable color in plain or no-color layouts.

Follow-up: `/art crystal "PATH"`, `/art default` and `/art status` let users change or inspect art in the running hub. Loading is asynchronous and serialized; a bad selection leaves the previous art in place. A real-renderer integration test covered custom selection, failure and restoration without restarting. These selections last only for the current run.
