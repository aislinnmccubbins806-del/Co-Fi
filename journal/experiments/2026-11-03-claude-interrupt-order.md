# Claude interrupt ordering

Found a race in which an interrupt could be sent before its user message, including through the Rust service where writes are handled by separate workers. Claude sessions now reserve turns before starting the prompt worker, wait for the message write before interrupting, and keep the turn reserved until any interrupt control finishes. Failed, finished or closed turns do not receive a late interrupt.

A deterministic local fixture delayed the write and checked that no interrupt was received before the user message. It then reported an interrupted result and completed a second turn without an extra interrupt. This passed using both the Python and Rust transports. The Claude session tests and existing hub manager and integration tests passed; no Claude service or account was used. Installed-provider cancellation, resume and multi-session behavior through the Rust stream bridge remain open.
