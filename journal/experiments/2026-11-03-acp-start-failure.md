# ACP terminal start failure

The bridge previously treated a definite Rust runner `start_failed` outcome as an uncertain terminal operation and stopped the provider session. It now reports a terminal request error without inventing an exit code. A kill against this known outcome succeeds because no child started; unknown outcomes still require failure handling.

An ACP fixture requested a command, had its executable replaced after the review appeared, approved the original request, received a failed-start error, released the terminal, and continued to another request. The real Windows Rust backend enforced the identity check. This does not verify an installed provider's response to that error.
