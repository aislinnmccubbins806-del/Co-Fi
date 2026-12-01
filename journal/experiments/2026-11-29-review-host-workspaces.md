# Review host workspace routing

A bounded independent review found that installed `/verify start` reused any still-running host started by the Hub, even after `/workspace` changed. That left new requests queued in workspace B while the reported host watched workspace A.

The frontend now tracks launched processes by resolved, case-normalized queue root. Switching workspaces can launch its own host, returning to an earlier workspace reuses its live host, and neither action terminates or approves work in another workspace. Rust remains responsible for per-request claims. Ten focused handoff tests passed, including the installed A/B/A sequence with two distinct host launches and no terminations.

Caffie's guidance now prefers `/verify start` on Windows and explains inherited permissions and the manual alternative. Five existing Caffie integration tests passed with the Rust backend enabled.

The `_aa1x0z2` wheel predates these two follow-ups and needs refresh before claiming packaged coverage. The real Kiro request remains unknown, with no host running at the start of this turn; no retry was attempted.
