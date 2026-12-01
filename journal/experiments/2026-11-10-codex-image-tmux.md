# Codex image submission through real tmux

Added `--codex-images` to scripts/verify-tmux-startup.py and a local app-server protocol fixture at scripts/fixtures/codex_image_preview.py. The disposable test registers Python as the fixture executable and places its app-server script in the disposable workspace; no real Codex executable, credentials, model, tools or network are used.

`python scripts/verify-tmux-startup.py --codex-images` exited zero. It opened real tmux/Cof-Ai, completed guided Caffie setup against the ACP fixture, created a separate Codex-protocol image-reviewer session, submitted a workspace PNG with a spaced filename, checked the recorded turn/start thread ID and exact text/data URL, observed the fixture response, closed the image reviewer and selected Caffie again. It then checked setup cancellation, quit and temporary-project removal.

This adds terminal and subprocess transport evidence beyond adapter mocks. It does not establish real Codex app-server acceptance of data URLs or authenticated vision. The original full-scope live checks remain required.
