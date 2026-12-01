# Late request resolution

The UI previously cleared staged answers by provider request ID when rendering a resolved notification. If that notification arrived late in the UI queue after the provider reused the ID and the user staged answers for the replacement, it could erase the new answers. Cleanup now relies on the live request's object identity, preserving the replacement while still discarding stale answers.

Terminal and manager tests passed for old and replacement requests, and the hub integration suite passed with the experimental Rust provider service. Answers still require explicit `/send-answers`, and a stale request handle cannot be used for its replacement.
