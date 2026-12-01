# Staged share session boundary

The user must now select the staged destination before `/discard-share` will discard a share, matching the existing review and send controls. Previously a command in a different selected session could silently discard it. A regression checks that the wrong session cannot discard the draft, that no draft reports an error, and that the destination can discard it. No prompts or shares are sent by discard.

The hub terminal suite passed 82 tests, and the role suite passed eight with the real Rust backend configured. This is local test coverage, not an authenticated provider or tmux test.

Follow-up: `/share` and `/share-live` now match source session names case-insensitively, like `/agent select`, while retaining the actual session name in the preview and rejecting a target as its own source. The hub terminal suite passed 82 tests. An installed OpenCode loopback also passed completed and frozen-live sharing with a local model simulator; authenticated provider behavior remains unverified.

An interactive Windows pseudo-terminal check used two local ACP fixture sessions in a disposable workspace. `/share source` staged output from `Source` for `Target`; an attempted discard while `Source` was selected was rejected, and the draft was still reviewable after selecting `Target`. Explicit `/send-share` submitted it to `Target`, which responded with its fixture review request. The hub closed and the workspace was removed. This did not use an authenticated provider or tmux.
