# Help navigation

The long `/help` output previously opened at its end, hiding the agent-creation commands until the user scrolled upward. It now opens at the beginning of the newly added help entry, and Page Down reaches the remaining commands. Existing session conversation remains in scrollback. The hub terminal suite passed 83 tests, including help before and during a session; the actual launcher also displayed the help screen in a Windows pseudo-terminal. No provider was started for that manual check.

Common local MSYS2 and Cygwin locations were checked for tmux; no executable was found. This does not replace the outstanding tmux session test.
