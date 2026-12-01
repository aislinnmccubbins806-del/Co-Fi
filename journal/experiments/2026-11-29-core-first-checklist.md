# Core-first checklist

The user explicitly approved separating core Cof-Ai from optional integrations and completing core first. Reorganized `docs/idea/cli-completion-audit.md` into C1-C10 core requirements and I1-I4 optional integration tracks. The former combined audit is retained as historical evidence. Updated the roadmap's active work order and the getting-started manual.

Core retains the original custom game, project sweep and quests, not just the terminal. Generic provider/API transport, roles, workflow execution, policy and image routing remain core responsibilities. Vendor-specific live behavior, creative editors, authenticated remote APIs and YouTube have separate acceptance gates. Missing accounts and CapCut setup no longer block core work. No existing integration is marked complete or removed from scope.

Next core evidence: current installed tmux layout/plain/input check, current source regression, and visible usability/demo review. Core acceptance remains unproven until those requirements are reconciled. No uncertain request was retried.

## Verification results

Current installed `0sgytd4u` passed `verify-tmux-startup.py --rust-provider --layout --plain --input-burst --installed-python ...`: 80x24, 40x24, 40x12 and 110x30 layouts, complete short-screen review, explicit denial, exactly-once 665-character input, queued setup after close, Caffie setup, shutdown and temporary-directory cleanup. Exit zero.

Full source regression with Rust, installed OpenCode, pixel-art, Craft, Blender and local YouTube checks enabled completed in 272.403 seconds: 654 total, 651 passed, one skipped, two errors. Log: `.tools/core-first-regression-2026-11-29.log`. Errors are `test_pdfcraft_create_save_export_and_fresh_reopen` and `test_pdfcraft_image_pages_export_and_scope`, both JSONDecodeError parsing `hub.responses['artist']` after reviewed calls. This does not establish whether the defect is the adapter, native application, shared lifecycle or test synchronization. Track under I2 and revisit shared code if diagnosis implicates core. Do not report the full run as passing.

The getting-started source manual now explains the core/integration distinction and correctly states that native wheels bundle Rust services; Cargo is for source builds. The existing wheel predates this documentation-only change.

The custom-engine suite also passed all thirteen tests in 26 seconds (`python -m unittest discover -s game/custom_engine/tests -q`). This verifies automated playability/argument behavior, not a human-visible demo review.
