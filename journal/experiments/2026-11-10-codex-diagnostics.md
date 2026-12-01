# Codex profile diagnostics

Extended /doctor profile diagnostics to Codex-protocol providers even when Kiro is not configured. An unavailable Windows profile lookup reports the observed HRESULT and a normal-terminal startup probe command rather than implying that a home override repairs the OS lookup. Home-related Codex disconnects now use the same distinction; available-profile configuration errors retain the existing provider-home guidance.

The Codex startup probe accepts --provider NAME, uses that registration and its home settings, and records the actual bounded provider name. /doctor emits the matching alias command. Diagnostics do not start providers, send prompts or change configuration.

Seventeen provider-home/diagnostic tests passed. Two probe tests passed after adding alias coverage to the real local subprocess fixture. The normal-user Codex startup result is still pending; no authenticated model/vision result is claimed.
