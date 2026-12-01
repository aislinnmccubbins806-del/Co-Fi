# Readable ACP approval options

Kiro and other ACP providers include offered option IDs in their permission request, but the hub previously displayed them only inside raw request JSON. The session display and `/request` now summarize the IDs as JSON strings under `ACP option IDs`; the adapter still validates the actual decision against the provider's offered set. Malformed or duplicate option lists do not produce a summary, and oversized IDs are not reproduced in the summary.

Terminal tests cover ordinary and space-containing IDs, duplicate IDs, control-character escaping and request review. JSON display escapes are not slash-command escapes. Installed-provider permission verification remains open.

Follow-up: `/choose REQUEST NUMBER` now selects the exact ACP option by its displayed index, including IDs that cannot be typed directly. The selection is bound to the selected live session and request identity. Invalid, stale and cross-session choices are rejected. `/approve` and explicit cancellation remain available.

The installed OpenCode loopback was then repeated through both Python and Rust transports using `/choose` to reject the simulated temporary write; neither run wrote the marker. These use a local model simulator, not an authenticated service.

The review display now puts each numbered option on its own line and includes the provider-supplied name and kind when present, alongside its ID. Long labels are identified as such rather than silently shortened, and terminal controls are escaped. Terminal tests and the installed OpenCode Rust-transport loopback verified the display and rejection of a simulated write.

After this change, the installed OpenCode loopback using the experimental Rust transport again presented a simulated temporary-write permission; explicit rejection prevented the write. Its two sessions also kept prompts separate and required review before sharing. The model was simulated locally, so this does not verify an authenticated service.
