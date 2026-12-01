# Local image evidence through Craft Anything

Implemented a Rust-owned adapter for local PNG comparison and investigation reports. Python exposes the helper and command help; native dispatch, bounded arguments, file checks and single-use approvals remain in Rust. Each helper atomically creates a separate workspace `.cany` investigation directory. Existing investigation imports and session restoration are not implemented.

The restricted allowlist covers session/investigation/unknown inspection, briefs, revision-based plans, unknowns, handoffs, evidence-linked findings, evidence retrieval, Markdown reports and PNG comparison. It excludes settings, account authority, code execution, browser operations, evidence imports and native approval tools. Native schema root `$defs` are retained when composing restrictions so plan/evidence references resolve.

Inputs are workspace-contained regular PNGs up to 400 KiB each and 2048 pixels per side. Checks run before staging and dispatch. Review does not freeze file contents. Native decoding establishes comparison results; header checks alone do not. Restricted mode and wrapper validation are not an OS sandbox.

Verification:

- Focused native hub integration passed: one changed pixel out of two, evidence-linked finding, plan, unknown, handoff and report; denied report creates no file; a second helper has separate state.
- Rejects unsupported authority tools, malformed plans, inline data, outside paths, oversized files and non-Markdown reports. A file grown after approval is rejected at dispatch, and that approval cannot be replayed.
- Real tmux passed with `python scripts/verify-tmux-startup.py --rust-provider --craft-anything`: keyboard review, measured comparison, denied/approved report, evidence text, helper close, setup cancellation and hub shutdown. No model account used.
- Read-only review found no concrete issues in containment-before-read, project isolation, allowlist or schema composition.
- Regression checks passed: all 17 native Craft hub tests, 11 image-command tests and 5 Caffie tool tests. Rust library checks: 75 passed, one existing profile-dependent test ignored. The Caffie tests were rerun with the required Rust backend environment enabled after an initial skipped invocation.

Two test assumptions were corrected: Windows canonical paths carry an extended-path prefix (identity now checked with `samefile`), and native Markdown reports summarize pixel measurements in prose rather than JSON fields. Neither required weakening runtime validation.

The manual, `/app schema craft-anything`, Caffie tool guide and roadmap now describe the workflow. Existing `/image` commands separately support local browsing/metadata and explicit provider image submission. Authenticated vision interpretation and artistic quality remain unverified. A subsequent refreshed wheel includes this adapter and passed installed tmux checks; see [installed verification](2026-11-10-investigation-wheel.md).
