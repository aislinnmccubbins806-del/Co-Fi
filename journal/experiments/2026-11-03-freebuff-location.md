# Freebuff executable location

The installed Freebuff Bun package is present, and its local launcher source identifies `%USERPROFILE%\.config\manicode\freebuff.exe` as the Windows binary. This restricted environment received access denied when checking that folder; the 8 KiB executable in `.bun\bin` is the launcher, not evidence that the downloaded program can run here. The user was asked to copy only the program into the shared workspace for initial inspection. No credentials or provider configuration were requested or read.

No Freebuff process, review, provider protocol or model turn was verified in this check. The package's local README describes an interactive CLI but does not establish Cof-Ai protocol compatibility.
