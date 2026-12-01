# Real terminal image submission and setup regression

Extended `verify-tmux-startup.py` with `--images`. The existing local ACP setup fixture advertises image input only under this option. The verifier copies the Rust image packager into its disposable workspace, enters a quoted image path containing a space through tmux, and compares the provider-received PNG bytes and question with the original. A missing image must send no additional provider prompt. These are protocol checks, not model vision tests.

The first combined run passed image delivery but then appended a new setup command to retained failed-command input. The captured terminal showed the combined draft. The driver now explicitly uses Ctrl+U before typing each new command. Its failure cleanup also attempts `/quit` and waits for the hub to close before killing the dedicated tmux server; the first forced shutdown had left a native executable locked during temporary-directory cleanup. The broad Windows cleanup uncertainty remains open.

The second `python scripts/verify-tmux-startup.py --api --images` run exited 0. Observed checks: fresh socket/startup, Caffie context review before session creation, model selection before first task, API preset/configuration/preview without external calls, one bounded delegated helper call, exact image delivery, missing-image rejection, close-during-setup recovery, hub exit/session removal and temporary-project removal. No authenticated provider or paid model was called.

Focused Python checks also passed: 3 image-input tests, 3 tmux launcher tests, 31 ACP lifecycle tests and 2 installer tests. Full release verification, live provider callbacks and real model visual review are not established by these checks.
