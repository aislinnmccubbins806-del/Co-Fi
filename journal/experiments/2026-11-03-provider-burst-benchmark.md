# Provider event burst benchmark

The local provider benchmark now includes a burst of numbered events before each response and verifies every event's contents and order. The burst size is configurable from 1 to 100; it uses the same temporary fixture for both transports and does not contact a model service.

In one run with 100 measured calls and 16 events of 256 bytes per burst, Python's median was 3.542 ms (P95 4.548 ms) and the experimental Rust bridge's median was 6.951 ms (P95 10.328 ms). These are local fixture measurements, excluding startup and network. Four-session results varied by payload, so they do not justify a blanket speed claim or changing the default.

Considered a one-way event acknowledgement to reduce an extra bridge round trip. It was not retained because completing a provider response before confirming that the service accepted the acknowledgement would weaken the current event-order failure guarantee. A future optimization needs to preserve confirmed ordering and be tested under failure and load.

Follow-up: the shared Python-side JSON-RPC stdout reader used an unbuffered pipe, making `readline` expensive for larger frames. It now uses a buffered reader while writes remain unbuffered and the Rust event acknowledgement remains confirmed. In a separate 100-sample run, the same 16-event fixture produced a Python median of 0.424 ms (P95 0.744 ms) and Rust median of 2.484 ms (P95 3.176 ms). Measurements are local and vary between runs; they do not establish real-model speed.

Tests cover split UTF-8 across pipe writes, multiple frames per write, oversized incomplete frames, and bounded shutdown when a descendant inherits stdout. The real installed Codex and OpenCode loopbacks passed through the Rust bridge with local simulated models, including OpenCode rejection, cancellation and restoration. A first wrapper implementation produced resource warnings; stream ownership was corrected before these checks.

The full Python suite was rerun with both Rust backends, isolated OpenCode startup and pixel art enabled: 392 tests, no failures, one skipped directory-symlink test.

The Claude stream transport inherits the same buffered Python-side reader, and its Rust bridge also uses it for the private service. A local fixture split a UTF-8 character across writes and sent a stream event and control response together; both the Python and Rust Claude transports preserved the event and response separately. No authenticated Claude service was contacted.
