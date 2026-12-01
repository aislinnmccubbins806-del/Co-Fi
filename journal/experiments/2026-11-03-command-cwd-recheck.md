# Command working-directory recheck

The Rust command proposal validates and canonicalizes the starting directory before approval. The Windows worker now rechecks that same canonical directory immediately before launching the executable; a missing or redirected directory reports start failure instead of launching from the changed location.

A real Windows runner test approved a command, replaced its working directory with a junction pointing outside the workspace, and verified the command did not start or create its marker. The remaining runner tests passed, and the rebuilt release backend passed the hub user-command test and all 16 ACP terminal integration tests. This is not an atomic filesystem guarantee: a directory can still change after the recheck, and a command retains normal operating-system access.
