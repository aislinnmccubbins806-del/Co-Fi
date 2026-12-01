# Session-scoped slash command recall

Up and Down now browse accepted slash commands in the active composer; Down returns to the draft that was present before browsing. Left and Right retain each session's draft and history separately. Recall never executes a command until Enter is pressed. Histories contain up to 50 commands, including arguments, in memory only; ordinary prompts are excluded and histories are discarded on session close or workspace change.

Terminal tests passed for draft restoration, session isolation and bounds. In an interactive Windows pseudo-terminal with an isolated local fixture, Up recalled `/help` and Down restored a typed draft. This was not a tmux test.
