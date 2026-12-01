# Session event budget

Added a separate estimated 4 MiB payload budget to each session's UI event queue, in addition to its existing count limit. Oversized bursts disconnect the affected session and report lost activity rather than silently continuing. The estimator handles local non-JSON objects and cyclic containers without copying or changing request identity. Its estimate is not a complete Python memory limit and does not account for mutable objects changing after enqueueing or all other allocations.

Manager tests exercised byte overflow and confirmed a second session stayed ready. ACP terminal integration and hub integration tests passed. Installed OpenCode with a local model simulator passed separate sessions, reviewed sharing, permission rejection, cancellation and restoration through both provider transports. No authenticated service was contacted.
