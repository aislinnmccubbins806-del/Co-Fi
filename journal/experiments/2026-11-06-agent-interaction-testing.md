# Agent interaction and resource investigation

The user reported WinError 1450 at the terminal idle `time.sleep(0.01)` call after restoring Caffie. That establishes an OS resource-allocation failure, not its cause. No unrelated processes were stopped and no unknown provider action was retried.

Testing found and fixed two concrete issues:

- The installed Codex/OpenCode verifier still assumed `/new agent` immediately created a session. It now completes context review, creation and model selection before messaging.
- Resume guidance recommended `/agent close NAME`, but only selected-session closing existed. Named, case-insensitive closing is now supported and preserves another selected session's draft. Help and manual were updated.

The mixed-provider verifier now closes both completed sessions, restores each by saved name, checks unchanged provider session IDs and sends another turn. Installed executables use dummy credentials and loopback simulated responses, not authenticated models. No Claude test was run.

Three Python-transport lifecycle cycles passed. Each ended with exactly 159 host handles and one Python thread after garbage collection and cleanup. A reusable verifier writes bounded growth-check reports under `.tools`. These measurements do not cover every OS resource or prove absence of leaks. The reported crash was not reproduced.

Two additional Rust-transport cycles passed with the same 159 handles and one Python thread after each cleanup. Reports: `.tools/provider-lifecycle-report.json` and `.tools/provider-lifecycle-rust-report.json`.

Actual tmux startup, Caffie review/model/first-task delivery, quitting and session removal passed using a local ACP fixture. Five resume tests and 103 terminal tests passed. Kiro v1 startup in the restricted profile failed with `home directory not found` and unavailable Windows profile lookup; `.tools/kiro-startup-2026-11-06.json` records that result. OpenCode's normal-profile startup probe also disconnected during initialization. Authenticated model interaction remains unverified in this environment; isolated local-provider tests passed.
