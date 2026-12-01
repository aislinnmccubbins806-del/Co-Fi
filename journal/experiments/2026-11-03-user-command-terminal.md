# Direct user commands in the terminal

Used the isolated fixture preview in an interactive Windows pseudo-terminal and selected `user-only` command policy. A directly submitted `/run cmd.exe /c echo ...` displayed its marker and an observed exit code of zero. A running Python sleep command was cancelled with `/run-cancel`, which displayed an observed `cancelled` outcome. A subsequent direct command produced its marker and exited successfully. These were local user-origin tests; no agent command or authenticated service was used.

The screen originally described the command as using "no shell", even though the user explicitly supplied `cmd.exe`. Changed the message to say no shell is **added**, accurately describing direct argument execution. The tmux and wider-platform checks remain open.
