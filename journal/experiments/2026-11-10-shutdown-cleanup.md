# Shutdown cleanup verification

Hub shutdown attempts remaining conversation finalization, writer close, user-run close, manager close and backend disposal after an earlier operation fails, then raises the first observed error. Command backend failures do not skip later backends or the role backend. Worker-start exhaustion falls back to inline owned-backend disposal. Helper controller bridge failures no longer skip backend close; API backend failures no longer skip the bounded worker join.

Evidence:
- 11 shutdown regression tests passed, including a real local Python provider process exiting despite a helper bridge close failure, logging failure with multiple backends, worker allocation failure, API worker joining, and existing manager shutdown cases.
- Nine conversation-log tests passed with the native Rust backend enabled (no skips).
- `python scripts/verify-tmux-startup.py --images --layout --plain` exited zero. Real tmux covered guided Caffie review/model/first task; layouts 80x24, 40x24, 40x12, 110x30; exact PNG payload delivery to a local ACP fixture; missing-file rejection; complete narrow review paging and explicit denial; setup cancellation; quit; temporary-project removal.

Limits: authenticated providers were not called. Bounded joins do not guarantee that a hung external process finishes; late errors after a join timeout may not be returned. Inline cleanup on thread exhaustion uses the individual backend cleanup bounds. No claim that every Windows resource-exhaustion or file-lock cause has been eliminated. No retry of external work was introduced.
