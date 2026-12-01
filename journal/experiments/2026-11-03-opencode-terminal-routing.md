# OpenCode terminal routing check

An interactive Windows pseudo-terminal run used two installed OpenCode sessions, `/transport rust`, an isolated temporary profile and a local model simulator. `/New Agent` and `/agent new` started the sessions; each received a separate prompt and completed a turn. A response was staged with mixed-case `/share`, reviewed and explicitly sent to the second session. Left-arrow switching selected the first session, and `/inbox` showed both turns and the share activity. The simulator observed separate initial prompts and the shared response in the follow-up to the intended session. The temporary workspace and test harness were removed.

This combines the real terminal UI, installed OpenCode process and experimental Rust provider transport, but uses a simulated model. It does not verify authenticated model behavior, provider-owned tool permissions or tmux.
