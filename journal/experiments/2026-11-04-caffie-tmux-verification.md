# Guided Caffie setup in real tmux

Extended `scripts/verify-tmux-startup.py` to run the current Caffie setup in a disposable deep-path project under actual tmux. The copied app uses an isolated LOCALAPPDATA provider registry and a local ACP subprocess fixture. No authenticated provider is launched, no external model is called, and no fixture tools run.

Observed: fresh socket creation and hub startup; `/caffie setup-fixture` displays the reviewed template before any provider process starts; `/setup create` exposes fixture model choices without a prompt; `/setup model fixture-two` changes the provider settings; the first task produces a visible fixture response. The protocol log contains exactly one prompt with both Caffie instructions and the task, after the model-change request. `/quit` removes the tmux session, and the disposable project is removed. The verifier's finally block stops its dedicated temporary server on failure too.

Result: passed on November 4, 2026. This verifies terminal interaction and protocol ordering for this flow. It does not verify real model access, provider instruction compliance, clean-machine installation, or all pending provider callback and release checks in the roadmap.
