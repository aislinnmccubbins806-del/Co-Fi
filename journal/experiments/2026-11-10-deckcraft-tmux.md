# DeckCraft terminal and data-slide checks

Added `--deckcraft` to `scripts/verify-tmux-startup.py` and ran it with `--rust-provider`. The real terminal test passed guided Caffie fixture setup; native slide creation and workspace image insertion; denied save with no file written; approved PPTX save with title and embedded media checks; PNG export and `/image --inspect` on the selected text-only app helper; original image preservation; agent close, setup cancellation, quit, session removal and temporary-project cleanup. No model account was used.

Expanded the native DeckCraft hub test with a second slide containing a two-by-two table and a column chart. The targeted test passed in 1.487 seconds. Table text is present in saved PPTX XML; fresh-process reopening and inspection return the table content and chart title. This adds persistence evidence for the exposed table/chart primitives, not visual layout or numerical chart-render fidelity.

The source checkout and current native service were tested. The prior standalone wheel still predates DeckCraft. Human visual review, other export formats and live-model authoring remain unverified.
