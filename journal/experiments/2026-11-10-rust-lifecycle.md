# Repeated hub lifecycle under Rust provider transport

Added --fixtures mode to verify-provider-lifecycle.py. It launches real local Python protocol peers through the selected provider transport, uses public /agent new/select/close and /save-session commands, verifies replies, closes the hub and removes the disposable workspace. No installed model client, account or remote service is used. Reports distinguish fixture mode from the existing installed Codex/OpenCode loopback mode.

The first attempt exposed a verifier path bug: a relative Rust-service argument was resolved against the disposable workspace by /transport. No provider work started. The verifier now resolves and validates the service file before creating the workspace. Retained initial failure: .tools/provider-fixture-rust-lifecycle.json.

The corrected four-cycle Rust run passed. Every post-cleanup sample recorded python_threads=1 and host_handles=143. Report: .tools/provider-fixture-rust-lifecycle-check.json. Session logs, provider processes and per-hub resources were exercised; the first completed cycle remains the warm-up reference. No provider/authentication bypass was attempted.

This does not certify machine-wide resources, all descendants on every platform, authenticated model cancellation, or the absence of intermittent leaks. Existing normal-profile startup and visual-review requests remain pending; the overall release checklist is not complete.
