# Disconnect notice race

When a full transport event queue was drained by the consumer between a failed enqueue and the attempted eviction, both transport paths could give up without publishing the disconnect. They now retry after a concurrent drain, and disconnect reason and diagnostic lengths are bounded so the final event fits the queue budget.

A deterministic fixture reproduced the full-then-empty sequence for both default and Rust bridge transports and confirmed the disconnect was published. The default JSON-RPC, Claude stream and Rust bridge transport suites passed. This check uses local fixtures and does not establish authenticated-provider behavior or tmux compatibility.
