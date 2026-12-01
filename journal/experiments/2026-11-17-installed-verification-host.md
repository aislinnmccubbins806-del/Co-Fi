# Installed verification host

Removed the source-checkout-only limitation. Native wheels now bundle the eighth Rust executable, `cofai-verification-host`, and both fixed startup probes. Installed queues/cwd use the selected workspace; probe code comes from shipped resources. Source builds retain the checkout queue. The user-launched host accepts `--probes PROBE_ROOT` from its launch command, never from queued requests. Legacy syntax remains supported. Exact arguments and probe paths are reviewed; Python uses `-I` to exclude environment/user-site/workspace import shadowing. All worker paths still require explicit per-request review and process ownership.

Nine Rust handoff tests passed, including both checks selecting trusted probe resources instead of workspace shadow scripts. Seven frontend, five Caffie and three manual tests passed. The refreshed wheel passed all seventeen offline install checks; eight native binaries, twelve manuals and two probes matched build inputs by SHA-256. Installed probes ran `--help` under isolated Python. Installed hub host/request/list/status commands worked without starting a provider, claiming a request or producing a report.

Actual tmux passed with `--rust-provider --verification-handoff --installed-python .tools/clean-cli-install-g_dx91c9/checkout/.venv/Scripts/python.exe`: pending listing, explicit denial with no execution, approved fake probe, validated report and final-state inventory, guided setup, shutdown and temporary-project cleanup. Fake probes used an explicitly selected separate fixture resource root; no application source or native binaries were copied into the terminal workspace. No authenticated provider was launched.

Artifacts:

- Wheel: `.tools/clean-cli-install-g_dx91c9/wheels/cof_ai_companion-0.1.0-py3-none-win_amd64.whl`
- SHA-256: `0afc3531dcd9f0bc898fca3661bf640a923eb975895c2dfa726f2258be3ee3c4`
- Report: `.tools/clean-cli-install-g_dx91c9/report.json`

This supersedes older packages for the verification helper. The real queued Kiro request was not run. Normal-profile execution still needs a user-launched host and explicit approval. CapCut, authenticated account/vision and human visual checks remain incomplete. This turn ran targeted, installation and terminal checks; full-suite baseline results remain in earlier records.
