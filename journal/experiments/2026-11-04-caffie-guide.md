# Caffie starter guide

User testing exposed confusion between template preview and saved workspace roles: a subsequent lookup returned only `role not found`. The preview now gives the exact create command for that template, and missing-role lookup explains the distinction and recovery step. A real Rust integration test reproduced the missing Caffie role, checked the guidance, then created and retrieved it successfully. All nine role tests passed. Existing roles are not replaced and no provider is started by preview or inspection.

Added Caffie as a customizable team-guide and agent-doctor role. The welcome notice and `/help` expose `/caffie`, a local walkthrough that previews the role, creates it through Rust, selects a provider and stages instructions for explicit review/application. The role emphasizes plain-language teaching, shell/context awareness, minimal diagnostics, separation of observations from assumptions, deliberate sharing and unchanged permission boundaries.

Eight role tests and 102 terminal tests passed. The walkthrough/preview test verifies no session is started, no instructions sent and no workspace role file created by merely viewing the guide. The actual Rust backend created and read back the Caffie template in a disposable workspace. No claim is made that a live model follows the persona; that remains a user-facing behavior check.

The user also reported the Kiro resume workflow ran well before exploring `/help`. This is user-reported success; the exact restored marker response was not supplied.
