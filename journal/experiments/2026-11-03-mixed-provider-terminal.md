# Mixed-provider terminal check

An interactive Windows pseudo-terminal run started installed Codex and OpenCode in one hub using `/transport rust`. Each process used an isolated temporary profile and a separate loopback model simulator with dummy credentials. Both completed separate turns. The Codex response was staged with case-insensitive `/share`, reviewed and explicitly sent to the OpenCode session. Left-arrow switching and the activity trail also worked.

The simulators observed separate initial prompts and the explicit share in the OpenCode follow-up. The temporary workspace, profiles and harness were removed. This tests installed provider processes and the terminal interface against simulated models; it does not verify authenticated services, provider-owned tool permissions or a tmux session.

Added `scripts/verify-codex-opencode-loopback.py` to repeat the mixed-provider routing check without a terminal. It checks session separation, observes that staging alone does not issue a model request, sends the reviewed response explicitly, and verifies the source gets no new turn. It passed with both Python and Rust provider transports using isolated profiles and local simulators. It does not verify authenticated services, provider-owned tools or tmux.

The verifier now exercises the reverse share from OpenCode back to Codex as well. Both Python and Rust transport runs passed, including checks that the OpenCode source did not receive a new turn and its original prompt was not included in the shared Codex request. The simulator captures only disposable test requests in memory.
