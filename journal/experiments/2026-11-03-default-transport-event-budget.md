# Default transport event budget

The default Python JSON-RPC and Claude stream transports now share the experimental bridge's 4 MiB serialized-size budget for unread provider events, in addition to the count limit. Overflow closes the affected connection, fails pending requests and ensures a disconnect event is visible even when multiple queued entries must be evicted. This estimate does not cover all Python object overhead or other hub queues.

Local subprocess tests passed for oversized unread event bursts on both formats. Rust bridge transport tests also passed. Installed OpenCode using a local model simulator passed separate-session sharing, frozen partial sharing and cancellation followed by another turn through both the default and Rust provider paths. No authenticated service was contacted.
