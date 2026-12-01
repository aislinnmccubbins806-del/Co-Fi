# Installed Codex loopback regression

Using isolated temporary configuration and a local model simulator, the installed Codex executable passed model enumeration and selection, streamed response and resume, cancellation followed by a new turn, explicit cancellation of a proposed temporary write, and simulated service-error reporting. Each scenario passed through the Python and Rust provider transports.

The separate two-session role loopback passed through both transports, with the Rust transport selected in the hub for that run. Only the intended session received the explicitly reviewed instructions; both sessions retained `ask` despite the role's automatic-mode recommendation. These tests do not establish authenticated model behavior or role adherence, and no tmux session was involved.
