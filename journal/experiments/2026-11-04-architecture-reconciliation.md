# Architecture and security documentation reconciliation

The old architecture documents described only the initial read-only sweep and incorrectly said the CLI never launches agent providers and that Rust was a future extension. The current terminal hub explicitly starts provider subprocesses, offers reviewed context sharing, and has Rust-backed roles and opt-in command execution. Updated the system overview and security document to describe these paths separately, including provider-owned tools and network activity, workspace role files, inherited OS permissions, and the limits of command policy and display clearing.

This was a documentation correction based on the current implementation and manuals; it does not change runtime behavior or establish new provider compatibility.
