# Direct review console launch

Added `/verify start` to eliminate copying a wrapped PowerShell command. Python performs only frontend console launch with literal argv and CREATE_NEW_CONSOLE; the existing Rust host retains request validation, review, execution and report handling. No shell, elevation, automatic approval or retry is introduced. The command tracks the process it starts and prevents another launch from the same Hub while that process is running. Other CLI instances are not globally deduplicated; Rust one-shot claims remain authoritative.

Nine focused handoff tests passed, including exact argv, launch failure and duplicate prevention. A real Windows console smoke check launched the production Rust host against an empty temporary queue, confirmed it remained live, confirmed a second command did not launch another host, and checked that no requests were created. The test terminated only its owned empty-queue process and cleaned its temporary workspace. No provider or model was called.

The unresolved real Kiro claim was untouched. Source implementation and manuals are updated; the November 17 wheel predates this new frontend command. Account-backed verification and remaining checklist work are still open.
