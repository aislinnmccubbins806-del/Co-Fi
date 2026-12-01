# Live Caffie reviewed creation exercise

Following the successful user-run live discovery test, added `--create` to the Caffie verifier. It connects PhotoCraft before Caffie in a fresh disposable workspace and asks the model to discover schemas, then perform exact creation/inspection/save/export requests. The fixture is a 64-by-64 mint RGB 8-bit document with two designated artifact paths.

The delegated-call guard rejects other actions, changed dimensions/parameters and alternate output paths. Each native action is marked attempted before dispatch and cannot be retried. Review uses the actual session request identity through `SessionManager.respond_permission`; the script displays frozen native details and requires the exact input ALLOW for each action. Any denial, unexpected provider permission, stale decision or timeout stops the test without automatic retry. Saved outputs are checked for nonempty files, expected PNG signature/IHDR dimensions and SHA-256 hashes. Model descriptions alone cannot pass.

Validation: two guard/artifact tests passed, and two opt-in native PhotoCraft integration tests passed, including the exact new create/inspect/save/export fixture with the existing review panel. Script help/argument loading also passed. No live model creation is claimed yet; the user's normal PowerShell run is needed because the restricted environment previously denied OpenCode's profile-log access. Filesystem permissions were not weakened. Native artifact checks are not a visual assessment or fresh-session reopening test.

## User-run results and review diagnostics

The user subsequently supplied a successful live creation transcript for `.tools/caffie-chat-kt_hppgq/report.json`. Four explicit ALLOW decisions preceded successful native create, inspect, save and export responses. The verifier reported checking the saved files and 64-by-64 PNG header. This is user-provided execution evidence, not an independent visual inspection or fresh-session reopen by this agent.

An earlier run, `.tools/caffie-chat-dvpvxood/report.json`, stopped after ALLOW with `Unknown or already answered approval`. The precise cause remains unverified. The manager rejects missing/replaced requests and stopped sessions; the native helper also withdraws unanswered requests after 300 seconds. Previously the verifier recorded reviews only after successful delivery, losing the failed decision and its elapsed time.

The verifier now records each review before input, the human choice, elapsed review/response time, delivery status and failure details. Failed delivery still stops without retry or approval of a replacement. Four focused tests passed, including successful delivery, denial, stale-review failure with exactly one response attempt, and existing fixture/artifact guards. No additional live model calls were made for this diagnostic change.
