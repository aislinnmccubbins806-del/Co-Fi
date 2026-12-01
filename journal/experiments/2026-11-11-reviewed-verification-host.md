# Reviewed verification host primitive

The user asked for primitives that make environmental verification practical instead of repeatedly stopping at the boundary. Added a Rust source-checkout helper and unified CLI commands:

- `/verify host` displays a normal-PowerShell host command; it does not launch it.
- `/verify request kiro-startup` and `/verify request codex-startup` queue fixed requests only.
- `/verify status ID` reads shared status and validated startup evidence.

Rust owns fixed-check validation, bounded JSON reads, traversal/reparse rejection, atomic claim creation, explicit per-request `RUN ID`/`DENY ID` review, process execution, timeout and report validation. The host and each review worker establish Windows kill-on-close job ownership before spawning descendants. The worker cannot bypass review even when invoked directly. Claimed requests are never automatically replayed, including after interruption or invalid input. Request fields cannot specify an arbitrary executable, command or arguments. Reports must match the requested provider/check and remain explicitly unauthenticated evidence.

The host executes trusted checkout Python probe code and the user's configured provider executable. The user launches it in their normal terminal; no sandbox permissions are changed. No model prompt is requested. This first primitive supports startup checks only, not CapCut control, account connection or visual verification. It is source-checkout-only; the previously built wheel does not include it.

Verification completed:

- Four Rust handoff tests passed: strict contract, one-shot claim, bounded input and provider/check matching. One initial test-expression compile error was fixed before passing/building.
- Five frontend tests passed, including displayed-only host launch, fixed subprocess argv, unsupported checks, source-only restriction and unknown timeout without retry.
- Five Caffie guidance tests, three shipped-manual tests and 103 hub-terminal tests passed.
- Built `.tools/cofai-rust-target/release/cofai-verification-host.exe` offline with one Cargo job.
- `python scripts/verify-tmux-startup.py --rust-provider --verification-handoff` passed in real tmux. A second terminal denied one request (no sentinel/probe execution), approved a separate request (fake startup script only), collected its fixed report and showed status in Cof-Ai. Guided setup, quit and temporary-project cleanup also passed. No real provider/account was used by that test.

Prepared real startup request `28992-1794444533184251200`, state `pending`, under `.tools/verification-handoff`. It has not executed. It awaits a user-launched normal-profile host and explicit review. A passing future startup report will still not establish model/tool access. This provides a concrete path to obtain the missing evidence without users repeatedly copying probe commands and report output.
