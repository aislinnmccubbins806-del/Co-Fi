# Concurrent provider transport measurement

Extended the local transport benchmark with up to 32 concurrent workers sharing one session. Each fixture response returns a unique request token, which the caller checks before recording the sample. This covers a distinct workload from the existing independent-session and ordered-event-burst cases; it does not exercise provider permissions or real models.

On this machine, one run with 100 measured calls and up to eight in-flight requests reported a Python median of 0.412 ms and experimental Rust bridge median of 0.929 ms. The 16-event burst medians were 0.235 ms and 1.990 ms respectively. These are local measurements with startup excluded; scheduling and system load affect results, and neither measurement predicts authenticated provider or network latency. The Rust bridge remains opt-in while compatibility and performance work continues.

A second run with 50 calls, up to 32 concurrent requests and bursts of 100 events also completed with matching response tokens and ordered event checks for both transports. It was a local stress sample, not proof of all concurrency or provider workloads.
