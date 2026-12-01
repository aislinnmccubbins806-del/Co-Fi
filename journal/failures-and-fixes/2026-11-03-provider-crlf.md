# Provider response CRLF

An interactive ACP fixture used Cof-Ai's real Rust terminal callback and requested a command that writes a temporary marker and prints output. Explicit denial prevented the marker; explicit approval ran the reviewed command and produced the marker. The fixture returned the Windows CRLF output to the hub, where the carriage return was rendered as `?`.

Live agent responses now normalize CRLF to a newline, including when its two characters arrive in separate provider chunks. A lone carriage return remains sanitized as `?` when another character or a turn-ending event resolves it; pending carriage returns are scoped to their session. The hub terminal suite passed 84 tests and the real Rust-backed ACP terminal integration suite passed 17. Repeating the approved command in the Windows pseudo-terminal displayed `fixture result` without the stray marker. Temporary fixture files were removed. This is not an installed-provider or tmux test; provider history replay is a separate rendering path.

Follow-up: ACP replay now handles split CRLF per session and speaker, flushing an isolated carriage return safely when the speaker or replay phase changes. Complete Codex and Claude history text also normalizes CRLF. Codex history messages now each carry a `[History]` label instead of looking like live conversation; replay remains outside shareable responses. The hub terminal suite passed 85 tests and the hub integration suite passed 12 with the Rust provider service configured. The integration assertion was updated to require the new label.

Installed Codex and OpenCode resume loopbacks also passed after the change, using local model simulators and no authenticated service.

Additional tests verified pending carriage returns are handled on stopped, failed and disconnected turns and do not cross replay speakers. The hub terminal suite passed 86 tests. The full Python suite then ran 442 tests with the Rust integrations, pixel-art adapter and isolated installed OpenCode startup enabled: no failures and one skip.
