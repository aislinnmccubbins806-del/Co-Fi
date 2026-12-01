# Cross-provider submission boundary review

Followed the role-application duplicate-send finding through normal chat, reviewed sharing, resume and shared prompt dispatch. New fault-injection regressions reproduced local log/task tracking failures returning false after an accepted send for ACP (Kiro/OpenCode), Codex, offline Claude and API adapter kinds. Shared-context drafts remained reusable despite the first submission. Separate tests reproduced an OS worker-start error leaving an unsent session running and a local-history failure making an already-started resume appear rejected.

Implemented shared post-submission presentation bookkeeping for chat, role and share paths. Accepted submissions remain accepted even when display/log/task updates fail; shares and roles consume their draft at the acceptance boundary. Warnings distinguish local failure from the unconfirmed remote outcome. No automatic retry was introduced.

The common manager handles both RuntimeError and OSError on prompt-worker startup. It clears the busy state before aborting prepared input; failure to abort marks the session error and preserves the original allocation error. Resume now catches local-history setup failure after provider startup and reports it separately. Failed history queueing clears the loading flag and logging token, preventing automatic writes over unread saved history.

Tests use fault injection and isolated providers only. No authenticated model or paid Claude requests were made. These changes apply in the shared host layer rather than altering provider permission protocols.

Final validation: 577 Python tests ran successfully (25 skipped). Installed Codex and OpenCode passed separate-message routing, reviewed sharing, saved-name resume and follow-up replies through the Rust transport using local simulated responses. Actual model-service behavior remains distinct from this verification.
