# SoundCraft scoped audio integration

Inspected installed SoundCraft CLI help and MCP catalogue. Its headless MCP server provides repeatable automation read/write roots and protocol 2024-11-05. Added it to the Rust Craft adapter and `/app new` helpers. Rust permits eight named native tools and restricts generic execution to selection, volume, pan, undo and redo. Batch, live UI and other command IDs are rejected before native dispatch. Existing per-call frozen review, once-only approval, path revalidation, no unknown-outcome retry and native file roots apply.

First native run found that importing audio does not select a track. Added explicit `edit.select` to the permitted editing operations, using the actual imported track ID rather than assuming one. The failed fixture report remains at `.tools/soundcraft-native-vunjquo3/report.json`.

Corrected verifier passed at `.tools/soundcraft-native-lreju0qk/report.json`: generated local tone; rejected unapproved/denied/replayed execution and out-of-workspace paths; imported, selected and attenuated the track; saved `.scraft`; closed and reopened in a fresh native process; exported WAV. Output was 48 kHz, 16-bit, 12,000 frames (0.25 seconds), non-silent and below the expected attenuation bound. Original source bytes were unchanged. No audio hardware playback or listening review was performed, and no model/account was used.

Seven native Craft hub tests passed, including SoundCraft helper creation, live schema discovery, forbidden command rejection, reviewed session creation, denied save/no output, approved save and close. Four focused Rust Craft validation tests cover the adapter restrictions and path rules. Release craft service rebuilt. Documentation and Caffie's tool guide updated. Previously built wheels predate this adapter and need rebuilding to include it.

Remaining scope includes live model delegation, listening review and more audio-editing primitives. Opening arbitrary native projects is not an OS security boundary; roots constrain supported native file access rather than sandboxing installed application code.
