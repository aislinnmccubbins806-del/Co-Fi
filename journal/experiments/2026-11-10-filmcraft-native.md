# FilmCraft native verification and broad regression check

Inspected the installed FilmCraft 0.18.0 CLI help, MCP handshake/tool catalogue and native command descriptions. The actual installation is under `C:\Program Files\ArtCraft\FilmCraft`. Its MCP interface supports command discovery, execution, project/sequence inspection, media import, frame previews and live-UI tools. It has different launch flags from the existing scoped Craft helpers; no adapter has been enabled or permissions widened.

Added `scripts/verify-filmcraft-native.py --run`. It creates its own disposable workspace/data directory, uses no credentials or live editor, retains call evidence, and never retries failed calls. The first exploratory fixture saved/reopened an empty sequence and a separate synthetic matte. Inspection revealed that this did not establish timeline composition, so the verifier was strengthened to insert the matte and require one timeline clip, 24 frames, 64×64 dimensions and matching video tracks after fresh-process reopening.

The strengthened native run passed, with artifacts and report at `.tools/filmcraft-native-kayyt8b5`. A PNG preview was returned and its signature/IHDR dimensions checked. The image viewing tool denied access to the earlier preview; no visual assessment is claimed. Native project creation/reopen is evidence for implementing the adapter, not proof of Cof-Ai approval or scope enforcement. Those requirements remain open, including imported project/media references and export behavior.

The broad Python suite ran 587 tests successfully with 94 skips before adding the new verifier test. Skips remain unverified opt-in/environment-dependent coverage; they are not passing native checks.

The new verifier regression test passed separately: empty timelines, changed sequence names/durations and wrong dimensions are rejected. The complete offline Rust test command also exited 0, with one ignored test. Its Windows runner integration tests exercised junction-based path changes successfully; this evidence covers those explicit runner cases, not every application helper's filesystem access.

## Reviewed Cof-Ai adapter

Added a Rust FilmCraft command validator and connected `/app new filmcraft NAME`. It allows exact creation/source insertion/save/PNG-export contracts and inspection, rejects extra/implicit parameters and asynchronous exports, and uses the existing one-shot review and path recheck. FilmCraft starts a fresh headless project with its data directory inside the workspace. No live editor, imported project, external media, presets, arbitrary command batches or UI controls are exposed. This is an incremental creation adapter, not complete FilmCraft coverage or an OS sandbox.

Built the release Craft service offline. Rust policy regression passed. All three opt-in Craft hub tests passed, including FilmCraft sequence/matte creation and insertion, denied save with no output, approved save, real PNG export/header checks, outside-path rejection and consumed-approval replay rejection. Existing PhotoCraft creation/delegation tests also passed. Caffie's command guide, `/app schema filmcraft`, and manual now describe the supported operations and remaining limitations.

`python scripts/verify-tmux-startup.py --filmcraft` also exited 0. It opened the actual FilmCraft helper through the real terminal, displayed its catalogue and schema, closed it, returned to Caffie, completed close-during-setup checks and shut down cleanly with temporary-project removal. The tmux FilmCraft portion invokes no native editing tool; reviewed creation/export is covered by the separate hub test. No model credits were used.
