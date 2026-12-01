# Concurrent transport benchmark

Extended the local transport benchmark to run independent provider fixtures concurrently, with one event and one response per call. Each worker owns its own session, performs five warmups, and starts the measured calls together. The report includes median, 95th percentile and aggregate calls per second; startup is excluded.

In one Windows run with four sessions and 100 calls per session, the 256-character event case measured Python at 2.272 ms median and 1,731.9 calls/second, versus the experimental Rust bridge at 3.030 ms and 1,298.3 calls/second. The 4,096-character case measured Python at 15.522 ms and 255.0 calls/second, versus Rust at 17.029 ms and 228.9 calls/second. These figures include local fixture processing, Python presentation and the Rust service bridge; they are not model or network latency, and one run is not a general performance conclusion. The Rust path should not be advertised as faster based on this evidence.

The existing opt-in terminal input uses pipes. The local Windows SDK provides ConPTY APIs, but a real pseudoterminal still needs process creation, cleanup, resize and permission integration; no pseudoterminal support is claimed or enabled by this measurement.
