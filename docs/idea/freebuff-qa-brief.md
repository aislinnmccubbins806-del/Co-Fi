# Freebuff independent Cof-Ai review brief

Use this brief after Freebuff is installed and launched in the Cof-Ai project directory. Freebuff has not yet run this review.

The installed Bun package identifies the Windows program as `%USERPROFILE%\.config\manicode\freebuff.exe`. The restricted development environment can read the package launcher but is denied access to that configuration directory, so it cannot verify or run the program from there. A copy of the executable alone into `.tools/freebuff` has been requested; no credentials or configuration files are needed for the initial local help/protocol inspection. An executable copy is not proof that Freebuff is compatible with Cof-Ai.

> Review Cof-Ai as an independent tester. Focus on the Windows CLI hub, the Rust command backend, ACP request handling, per-session permissions, cancellation and cleanup, and the opt-in `--terminal-input` path. Look for security issues, confusing behavior, race conditions, and compatibility problems. Inspect the source and run relevant local tests. Do not use paid Claude service tests, send project contents to other agents, or change user configuration. Report reproducible findings with file and line references, steps, observed behavior, impact, and which tests you actually ran. Clearly distinguish confirmed defects from hypotheses. Do not modify files unless asked separately.

Suggested local checks, from the project root:

```powershell
$env:PYTHONPATH = 'agent-cli\src'
$env:COFAI_RUST_BACKEND_TEST = (Resolve-Path '.tools\cofai-rust-target\release\cofai-command-core.exe').Path
python -W error::ResourceWarning -m unittest discover -s agent-cli\tests -q
```

Rust checks require the project's locked Cargo dependencies to be available:

```powershell
cargo test --locked --manifest-path agent-cli\rust-command-core\Cargo.toml
```

The existing tests do not establish that every installed provider or terminal works. For installed Kiro and Codex, use the normal-profile procedure in [provider verification](../manual/provider-verification.md) and report any account usage. Do not claim tmux coverage unless a real tmux session was used.
