# Long review navigation

Long request and list output previously opened at the end, which could hide the beginning of the details from the first screen. New list entries now open at their beginning, using the same cell-aware wrapping as the display; Page Down reaches the remaining text and existing conversation remains in scrollback. This affects presentation only and does not decide or send a request.

A 40-column, short-height test verified a long ACP permission request starts with its heading and beginning, remains fully reachable across pages, and stays pending. The hub terminal suite passed 87 tests; the Rust-backed ACP terminal integration suite passed 17.

The same initial-position behavior now applies to newly staged and redisplayed role instructions, completed-response shares and live snapshots. A narrow-terminal test checks role and share previews begin at their headers, remain scrollable, and send nothing during review. The hub terminal suite passed 88 tests; the Rust-backed role suite passed eight. This does not yet establish that scroll position remains anchored while new events arrive during review.

Follow-up: reproduced queued agent output moving a scrolled view, then anchored the visible entry when session events are processed. Tests cover streaming output, a background session, bounded-scrollback eviction and returning to the latest output. If the viewed entry is evicted, the view moves to the earliest retained entry. Cached cell-row counts reuse existing wrapping to avoid re-wrapping unchanged selected-session history. The full suite passed 446 tests with one skip before the wrapping-cache optimization; afterward, the hub terminal suite passed 90 and the Rust-backed ACP terminal integration suite passed 17. This does not claim that every separate UI update or terminal resize preserves an anchor.

Asynchronous command-settings and audit results are now anchored in the same way when they arrive during an older review. A focused test checked the review remained in place and the result remained reachable with Page Down. The hub terminal suite passed 91 tests, and the Rust-backed role suite passed eight. Role staging can intentionally move the view to the newly requested preview; terminal resizing remains a separate behavior to verify.

After these changes, the full Python suite ran 447 tests with the Rust integrations, pixel-art adapter and isolated installed-OpenCode startup enabled: no failures and one skip.

The main loop previously redrew on keyboard or provider activity but not on a terminal-size change alone. It now detects a changed size and redraws without needing another event. A Windows main-loop test simulated a resize while idle, and all 92 hub terminal tests passed. Rewrapping can still change the position of scrolled text, and real tmux resize behavior has not been verified.

A follow-up used a real Windows pseudo-terminal and `mode.com` to resize from 80×24 to 40×20 and back. Both commands returned success and the hub redrew at each size without a keystroke. A help view was also exercised during the check, but scrollback anchoring across resize was not established. The temporary test harness and log were removed; tmux was not involved.

Conversation scrollback now tracks the visible entry and character position across rewrapping, while a view already following the bottom continues to follow it. A focused test covered 80×24 to 40×20 and back; the hub terminal suite passed 93 tests and hub integration passed 12. A real pseudo-terminal with a disposable preloaded conversation retained the same marked text through both resizes, with no input. The activity trail can still shift on resize; real tmux behavior remains unverified. The temporary harness and log were removed.

The activity trail now uses the same resize anchoring. A focused test and a real Windows pseudo-terminal with disposable activity entries retained marked entries at 80×24, 40×20 and 80×24; both resize commands succeeded and no provider was started. The hub terminal suite passed 94 tests. The temporary harness and log were removed. Real tmux behavior remains unverified.

The subsequent full Python suite ran 450 tests with both Rust backends, the pixel-art adapter and isolated installed-OpenCode startup enabled: no failures and one skip.

The activity trail now anchors a retained visible entry when new queued activity arrives. A test checks the entry remains on the same screen line as the bounded recent-activity list advances, and Page Down reaches the new completion. An idle fast path defers events arriving just after an empty-queue check to the next poll instead of repeatedly re-wrapping the trail. A local synthetic check with 100 fixture sessions measured 100 idle polls at 0.005 seconds; this is not a provider or end-to-end latency benchmark. Changes to an entry itself and real tmux behavior need further verification.

The subsequent full Python suite ran 451 tests with the Rust integrations, pixel-art adapter and isolated installed OpenCode startup enabled: no failures and one skip.

Follow-up: activity-trail anchoring now uses stable per-session and per-field identities and the last rendered snapshot, so a session status that changes before its UI event is drained does not appear to be a different entry. A 40-column test covers a status change that makes the row wrap. Recent activity entries are matched by content and neighboring context; identical repeated entries can be visually indistinguishable. The hub terminal suite passed 96 tests. Real tmux behavior remains unverified.

Recent activity occurrences now have distinct in-memory identities even when their displayed text is identical. A regression verifies that an aged-out occurrence is not confused with a later identical one; the trail moves to the oldest retained entry instead. The displayed text and bounded in-memory retention remain unchanged.

The subsequent full Python suite ran 453 tests with both Rust integrations, the pixel-art adapter and isolated installed OpenCode startup enabled: no failures and one skip.

The subsequent full Python suite ran 452 tests with the Rust integrations, pixel-art adapter and isolated installed OpenCode startup enabled: no failures and one skip.
