# Role startup preflight

Starting or resuming an agent with `--role` previously launched the provider before checking whether the role existed. The hub now checks the role in the background first and starts the provider only after an existing, displayable role is returned. Staging still requires explicit review and apply. The role is read again after startup, so an external change between checks can still result in an open session without a staged role; this is surfaced as a role error.

Local tests checked that missing roles do not start or resume a provider, and that valid startup and terminal resume still stage without sending a prompt. The installed Codex executable with a local model simulator received the exact reviewed role only after explicit application; the other session received nothing and both permissions remained `ask`. No authenticated model service was contacted.

The tmux executable is still missing and a fresh connection to the MSYS2 package server failed from the restricted environment.
