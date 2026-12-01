# Provider transport benchmark

Added a repeatable local sequential benchmark using the same subprocess fixture for Python and the experimental Rust service. It measures requests with 256- and 4,096-character payloads, with and without one event, excludes startup and warmup, and checks each response and event. It contacts no model service.

One Windows run with 100 samples per case measured Python medians of 0.091–1.931 ms and Rust bridge medians of 0.222–2.464 ms across the four cases. The Rust service was slower in every case in this run. This includes the extra service and ordered event bridge, and the two paths have different safety and buffering behavior. It does not measure concurrent workloads, startup, actual providers, network or model latency. The result does not justify claiming that the Rust bridge is faster or switching defaults solely for speed.

The workspace-local tmux executable and dependencies are still absent; the requested tmux test remains open.
