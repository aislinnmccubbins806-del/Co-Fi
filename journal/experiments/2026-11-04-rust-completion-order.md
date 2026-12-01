# Rust-backed completion ordering

A local ACP provider sent a final text update immediately before its turn response through the real Rust provider service. The test deliberately paused the manager's event consumer after receiving that update: the session remained busy and no completion was emitted. After releasing the consumer, the manager emitted the final update before the completion event. All 14 Python Rust-provider bridge tests passed.

This exercises the Rust service, bridge and manager ordering together; it is a local fixture, not an authenticated provider or a tmux check. The provider transport remains opt-in.
