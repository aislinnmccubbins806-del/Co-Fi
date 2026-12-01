# Rust Claude hub isolation

The hub integration suite now exercises the Rust stream bridge using local subprocess fixtures. A saved session resumes and displays fixture history without sending a user prompt until explicitly requested. Separate checks cover streamed output, explicit permission denial and selecting a model for only one of two processes.

Two simultaneous sessions were also given the same provider permission request ID. Denying the first left the second pending; allowing the second produced its own response without changing the first. All 11 hub integration tests passed with the Rust service enabled for these added checks. These fixtures do not establish real-service restoration or provider behavior, and no Claude account or executable was used.
