# Installed OpenCode regression

After the full suite skipped installed OpenCode checks because its path was not configured, both optional tests passed using the workspace-local executable and fresh isolated profiles. They checked concurrent and sequential session startup and closure without a model prompt.

The installed OpenCode loopback then passed with each provider transport, using an isolated profile, dummy credential and local model simulator. It checked two isolated sessions, explicitly reviewed response sharing, frozen partial-response sharing, concurrent session-scoped allow and deny decisions, another denied temporary write, cancellation followed by a new turn, and restoration without an automatic prompt. The Rust transport was selected through the CLI. These checks do not verify authenticated model behavior or that OpenCode uses Cof-Ai's optional command callbacks.
