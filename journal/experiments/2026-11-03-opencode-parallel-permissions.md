# Parallel installed OpenCode permissions

Extended the local-model loopback with `--check-parallel-permissions`. Two installed OpenCode sessions concurrently requested writes to separate files in a disposable workspace. The test rejected the second session's handle while the first was selected, then used the reviewed numbered options to allow the first write and deny the second. It confirmed the first file's expected content, the second file's absence, and that the second request remained pending after the first decision.

The check passed with both Python and experimental Rust provider transports. These are OpenCode-owned provider permissions with a local simulated model; the test does not establish authenticated model or Cof-Ai terminal-callback behavior.
