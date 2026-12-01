# User command timeout

Added `/run --timeout SECONDS -- EXECUTABLE [ARGUMENTS...]` for explicitly setting a 1–3600 second limit. The delimiter keeps Cof-Ai's option separate from executable arguments; the default remains 300 seconds. The limit flows through the existing Rust command contract and does not add a shell.

Local tests cover invalid limits, preserved executable arguments and the default behavior. A hub test with the real Windows Rust backend ran a slow child with a one-second limit, observed a timed-out outcome and confirmed that its delayed marker was not written. The terminal tests also passed. This does not change agent callback timeout behavior.
