# VectorCraft scoped illustration helper

Inspected installed VectorCraft 0.22.0 help and live MCP schemas. The native automation read/write roots imply headless execution and follow links. Added VectorCraft to Rust Craft support and the CLI app helper registry. Exposed dedicated drawing/paint/text/transform/pathfinder/undo/redo, inspection, open/save and export tools. Generic commands, batches and UI interaction remain excluded. Existing Rust file-path validation, single-use review and native workspace roots remain active.

Built the release Craft service offline. `verify-craft-native.py --run --app vectorcraft` passed actual rectangle creation, native save, PNG export at 612x792, fresh-process reopening and named-object inspection; unapproved/denied/replayed calls and outside-workspace paths were rejected. Retained report: `.tools/craft-native-ujxrx6vp/report.json`.

Four Craft hub integration tests passed, including the new VectorCraft native draw/save/export test with actual interactive review logic, explicit denial and generic/UI-tool rejection. Existing PhotoCraft and FilmCraft tests also passed. Caffie guidance and the creative-app manual include the adapter. Model authorship, visual review and other format fidelity remain unverified. App-provided roots are not an OS sandbox.

## Terminal verification and independent review

Added `--vectorcraft` to the tmux verifier. It authorizes only disposable native drawing/save actions and drives the real request panel with explicit keyboard choices. The run passed denied save with no output, approved drawing and native save, helper closure, switching back to Caffie, guided setup cancellation and hub quit. No model authored this fixture.

One bounded independent reviewer found no actionable defect in the allowlist, explicit path rechecks or native-root launch configuration. The reviewer did not independently validate the native application's internal enforcement. Four Caffie tool-guide tests also passed with the native backend enabled. `/app list` now distinguishes helper-supported apps from detected-only apps; that label is adapter availability, not evidence of successful startup or account access.
