# PdfCraft creation through real tmux

Added --pdfcraft to the terminal verifier. The disposable native test creates a PDF through the real request panel, reads the returned document ID from the terminal, denies a save and confirms no file, approves a save and checks its PDF header, exports text and verifies the expected content, then closes the helper and returns to Caffie. No model authors the fixture.

The initial combined VectorCraft/PdfCraft run exposed a verifier race: a generic [ready] text search matched Caffie's nonselected status while the new helper was starting. Cof-Ai rejected the early submission as not ready. Changed native helper calls and startup waits to match the selected recipient and its status; also corrected Codex-image and FilmCraft startup waits using the same pattern.

The corrected `python scripts/verify-tmux-startup.py --pdfcraft --vectorcraft` passed both native workflows, guided setup cancellation, hub shutdown and temporary-project cleanup. This is terminal/native-file evidence, not authenticated model execution or visual PDF quality.
