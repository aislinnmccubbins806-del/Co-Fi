# Inbox submission status

The activity trail previously described a prompt as `sent` immediately after scheduling its asynchronous provider turn. The write or request can still fail. It now says `submitted`, and a live task is labeled `Submitted` until an observed turn outcome is recorded. Completion still describes the provider's turn, not verified task success.

The terminal fixture checks separate completed and failed session activity and the live trail label. The user guide describes the distinction.

In an interactive Windows pseudo-terminal, a local ACP fixture displayed its numbered deny and allow options. `/choose @1 1` returned the fixture's deny option, after which `/inbox` showed the submitted message and observed turn completion separately. The fixture executes no user action; this was not a tmux or authenticated-provider test.
