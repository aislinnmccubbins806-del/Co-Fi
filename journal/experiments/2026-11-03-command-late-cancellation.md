# Command exit and late cancellation

Fixed a race in the Windows Rust runner where a cancellation or timeout could overwrite an exit result already reported by the command worker. The runner now retains that observed result when its own stop request arrives afterward. Invalid worker output or unexplained termination still reports an unknown outcome.

Rust classification tests cover the late-stop cases and uncertainty handling. The real-process runner tests passed, and the rebuilt release backend passed the hub user-command output and cancellation test. The targeted classification test does not reproduce every possible Windows scheduling race; wider lifecycle and tmux checks remain open.
