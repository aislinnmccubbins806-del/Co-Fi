# Codex startup probe and report contract

Observed installed Codex process start followed by connection closure before initialization; process exited 1 during cleanup. Windows profile lookup was unavailable. This is a correlated environment fact, not proof of the root cause. No model prompt was sent, and no environment/permission bypass was attempted.

Added scripts/probe-codex-startup.py using the configured Codex provider and existing home settings. It bounds each handshake step, emits only fixed status fields, never sends turn/start, cleans up, exits nonzero on failed/incomplete startup and creates reports exclusively. Rust verification now supports codex_startup with thread_start (distinct from ACP session_new), retaining unauthenticated imported-evidence labels. It also accepts the legitimate unknown profile diagnostic status.

Validation: two probe tests use real disposable local subprocesses (successful protocol fixture and process exit before initialization); they verify no prompt, no leaked thread ID, overwrite refusal, failure ordering and cleanup. Two native report tests passed; three Rust validator tests passed. Rebuilt the release command backend offline. Requested a normal-profile run from the user; live model access, image data-URL acceptance and vision remain unverified.
