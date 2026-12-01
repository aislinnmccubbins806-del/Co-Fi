# ACP provider diagnostics

The shared ACP adapter previously named Kiro in errors even when OpenCode or another registered ACP provider was selected. Its user-facing errors now identify the ACP provider or session instead. Kiro-specific startup and input-extension behavior is unchanged.

The adapter's 30 local tests passed. The installed OpenCode parallel-permission loopback also passed through the experimental Rust transport with a simulated model; authenticated behavior remains unverified.

The repository's `cof-ai.cmd` was also launched in a Windows pseudo-terminal after provider registry validation changes. `/providers` listed the local configured or discovered clients and `/quit` exited without starting one. This is not a tmux or authenticated-provider test.
