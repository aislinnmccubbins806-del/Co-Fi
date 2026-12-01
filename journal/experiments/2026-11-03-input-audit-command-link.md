# Input audit command link

Rust input audit records now include the ID of the command receiving each input request, including its decision, invalidation and delivery outcome. The terminal displays both IDs without including the input bytes. Records remain scoped to the live session and do not assert that a child consumed pipe data.

Rust permission tests passed for approved, denied and invalidated input paths. The 15 ACP terminal integration tests passed with the rebuilt Windows Rust backend; an automatic-input fixture checked that the displayed input ID links to the command's observed start and that the input contents do not appear in audit or activity. Terminal tests passed. Installed-provider input routing and tmux remain unverified.
