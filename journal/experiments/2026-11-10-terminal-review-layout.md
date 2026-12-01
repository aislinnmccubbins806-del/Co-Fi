# Terminal layout and decision review

Added `--layout` and `--plain` to the real tmux verifier. It checks selected recipient/composer visibility and inbox/back navigation at 80×24, 40×24, 40×12 and 110×30. Plain mode checks captured output for absence of SGR styling. A local ACP fixture presents a long permission request; the driver opens it at 40×12, checks Enter does not choose a default, pages to its final detail and explicitly selects denial. The fixture logs the exact response and performs no native operation.

Fixed two review-panel defects. Long Other answers previously showed only their beginning while typing; the field now follows the suffix with a truncation marker, preserves Unicode cell boundaries and retains the complete answer for final review. Page Up/Down previously jumped eight rows even when a short window showed only four, leaving some detail rows inaccessible by paging. Paging now uses visible detail height with one-row overlap. A regression demonstrated missing detail tokens before the fix and complete reachability afterward.

Seven review-panel tests and 103 terminal tests passed after the changes. The plain-mode real tmux run passed all four dimensions, scrollable request details, no-default Enter, explicit denial, close-during-setup recovery and shutdown with temporary-directory removal. No provider account or paid model was used. A fixture trigger initially failed because Caffie's guidance is prepended to prompts; the local sentinel now matches at the end of the prompt rather than requiring an unadorned message.

The separate default-appearance `--layout` run also exited 0 with the same layout/review/shutdown checks. This verifies those default-mode controls, not measured color contrast.
