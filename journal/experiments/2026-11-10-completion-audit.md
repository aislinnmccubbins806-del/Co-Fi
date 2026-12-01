# Completion audit and repeated installed-provider lifecycle

Reviewed the current roadmap, earlier release audit, native app limitations, YouTube guide, setup/delegation test coverage and lifecycle verifier. Added `docs/idea/cli-completion-audit.md` to distinguish implemented/locally verified behavior from unfinished requested features and external verification. The full goal remains incomplete; no completion or blocked status was requested.

CapCut creation/control is still unimplemented. Asked the user for the disposable empty `CofAi-integration-test` project path; no response arrived during this audit. Existing personal drafts were not inspected. Live provider callbacks, authenticated account workflows, human visual review and clean-machine/platform evidence remain distinct gaps. Existing user-provided Kiro/Codex/Caffie/PhotoCraft successes are retained as evidence rather than incorrectly called missing.

Ran the current installed Codex/OpenCode lifecycle driver for six cycles through the Rust provider service:

```powershell
python scripts/verify-provider-lifecycle.py --cycles 6 --rust-provider-service .tools/cofai-rust-target/release/cofai-provider-service.exe --report .tools/provider-lifecycle-release-audit.json
```

All six cycles passed. Each exercised separate initial prompts, explicitly reviewed shares in both directions, closing, saved-name resume and another response with the same provider session ID. The driver uses isolated temporary profiles, dummy credentials and local HTTP model simulators; no authenticated model account or tool call is exercised.

All six after-cleanup samples reported one Python thread and 159 test-host handles. Report: `.tools/provider-lifecycle-release-audit.json`. Temporary workspace cleanup succeeded in these cycles. This observes no growth in the measured host resources across this bounded run; it is not a machine-wide/process-tree leak test and does not establish the cause or permanent absence of historical Windows resource exhaustion or directory locks.

Updated the source provider-compatibility manual and roadmap with this bounded evidence. The prior wheel remains the latest packaged application and predates these documentation-only additions.
