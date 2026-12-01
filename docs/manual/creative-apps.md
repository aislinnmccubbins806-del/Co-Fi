# Creative application tools

Blender now has a local creation helper. A parent AI can supply a structured scene through the existing agent-tool interface; Rust validates the scene and controls command review and execution. The bundled Blender Python bridge uses Blender's native `bpy` API to create geometry, materials, camera and lighting, then save a real `.blend` and render a PNG. No model account is needed for the application helper itself.

Inside Cof-Ai:

```text
/app list
/app new blender artist
/app schema blender
/tool add render artist 1 "Create the supplied Blender scene; input must be JSON with scene and output_dir."
/tool grant PARENT render
```

For a direct local test, create a JSON file with exactly `scene` (the object from `scripts/creative/blender-scene-example.json`) and `output_dir` (a new directory within the workspace). Select `artist`, then run `/app task REQUEST.json`. The output parent must already exist. Inspect `/requests` and the specific `/request` before selecting the offered approval choice. A tool grant never approves execution.

Provide the parent agent the [scene schema](../../scripts/creative/README.md) and deliberate task context. The application helper receives the tool's exact structured input; unlike model helpers, it does not interpret natural-language tool instructions. A successful result contains artifact paths and explicitly requires visual review. Existing projects, arbitrary Python, textures, animation and editing operations are outside this first operation. App helpers cannot be saved as resumable provider sessions; artifacts remain ordinary workspace files.

Each operation has up to 300 seconds for review and 300 seconds for execution. Creative tool waits allow 630 seconds; the MCP bridge allows 660 seconds. Failure may leave partial output. No overwrite or automatic retry occurs. The installed Blender executable and bundled bridge are trusted dependencies; these checks are not an OS sandbox.

## PdfCraft document helper

Use `/app new pdfcraft documents`, then `/app tools` and `/app describe TOOL` to inspect the installed schemas. The helper supports document creation/open/list/info/close/save/metadata, text extraction/search/count, page text/rotation/insertion/deletion/movement, text/image export, page-image inspection and undo/redo. Each native operation requires explicit review. JavaScript, generic command runners, action execution, signing and printing are excluded.

Example creation request:

```json
{"tool":"doc_create","arguments":{"from":"text","text":"My project notes","name":"Project notes"}}
```

Use the returned `doc` number in subsequent requests. For example, `doc_save` takes `doc` and an absolute workspace `path` ending in `.pdf`; `doc_export_text` takes `doc` and an absolute workspace `.txt` path. Page numbers are **1-based**. Edits remain in memory until saved; closing a helper discards that state. Native roots constrain reads/writes, and Rust checks single paths and image-source `paths` arrays before review and dispatch. Existing destinations may be overwritten after approval.

Earlier native creation, two-page text editing, denied save, save/reopen and export checks passed. On November 29, the current restricted environment rejects PdfCraft image reads and PDF saves inside the configured workspace. Direct native calls reproduce the rejection; an inaccessible user-profile ancestor is consistent with its path-validation behavior. These two integration tests currently fail. Do not remove confinement or treat the older passes as proof of current operation. `python scripts/verify-tmux-startup.py --pdfcraft` authorizes a disposable native PDF creation/save/text-export test through the actual terminal review panel; it also verifies that denying a save writes no file. Image-source creation from workspace PNGs, save/reopen and PNG page export have also passed; broader imported PDF fidelity remains unverified. To create image pages, call `doc_create` with `from: "images"`, `paths: ["ABSOLUTE-WORKSPACE-IMAGE-PATH", ...]` and optional `dpi`. To export previews, use `doc_export_images` with `doc`, an absolute existing workspace `folder`, `format: "png"` and `dpi`. Native results report warnings or lowered resolution; inspect these before claiming fidelity. Review native warnings and rendered output before claiming a document is correct. No visual, accessibility, redaction or signature correctness is implied.

## VectorCraft illustration helper

In `/app list`, ?helper supported? identifies an available Cof-Ai adapter; ?detected only? does not mean the app can be controlled. Startup and native tool results still need verification. Create a headless helper with `/app new vectorcraft artist`. `/app tools` and `/app describe TOOL` show the installed schemas. Supported tools are `draw_shape`, `set_paint`, `add_text`, `transform`, `pathfinder`, `undo`, `redo`, `doc_inspect`, `open_file`, `save_file` and `export`. Generic command execution, batches and desktop interaction are not exposed. Native workspace read/write roots imply headless mode; no running editor is attached.

For example, submit this to the selected helper and review the request:

```json
{"tool":"draw_shape","arguments":{"shape":"rectangle","x":20,"y":20,"width":100,"height":80,"fill":"#94e2d5","stroke":"none","name":"My illustration"}}
```

Save with `save_file` and an absolute workspace `.vectorcraft` path. Export with `export`, an absolute workspace `.png` path, `format: "png"` and `scale: 1`. The default artboard is 612 by 792 points. Other supported native formats follow the installed schema; only native-save/PNG creation and reopen have been verified. Existing destinations can be overwritten after review. Imports may report warnings; inspect them before assuming faithful conversion. Binary inline output is not a visual review: export a file and submit it explicitly with `/image` to a compatible provider.

`python scripts/verify-craft-native.py --run --app vectorcraft` checks a disposable drawing, export, fresh-process reopening, denied writes, consumed approval rejection and outside-workspace rejection. The actual hub approval path has separate integration coverage. `python scripts/verify-tmux-startup.py --vectorcraft` also exercises a disposable native drawing/save task through the real terminal review panel, including denial with no file written. No authenticated model authoring or visual quality claim is made.

## Local image comparison and investigation reports

Use `/app new craft-anything investigator`, then `/app schema craft-anything`. This helper compares PNG pixels locally and keeps an evidence ledger, brief, plan, findings, unknowns and handoff notes. It does not use a model account. Each helper creates a separate `.cofai-investigation-*.cany` folder inside its workspace; these files persist after closing, but helper sessions cannot currently resume them.

Submit a request to the selected helper, replacing both paths with absolute paths inside its workspace:

```json
{"tool":"web_pixels_compare","arguments":{"before":{"path":"C:/your/workspace/before.png"},"after":{"path":"C:/your/workspace/after.png"},"tolerance":0}}
```

Inputs must be regular PNG files no larger than 400 KiB each, with dimensions 1..2048 per side. Rust checks paths, size and headers before review and again before dispatch; native decoding produces the comparison evidence. Optional `common_area` compares overlapping dimensions. Pixel differences measure change, not whether an image meets the artistic brief. Files are checked again but are not immutable snapshots while awaiting approval.

Use `/app tools` and `/app describe TOOL` for exact schemas. `core_brief_write` records the question; `core_investigation_show` provides the revision required by `core_plan_update`. `core_finding_record` must cite actual returned evidence IDs; `core_unknown_add` and `core_handoff_write` retain limitations and next steps. `core_evidence_show` retrieves evidence. Export with:

```json
{"tool":"core_report_write","arguments":{"path":"C:/your/workspace/comparison.md","format":"markdown","include_evidence":true}}
```

Every native call requires review, including inspection. Existing report destinations can be overwritten after approval. The restricted helper exposes no browser, code execution, account, settings, imported-evidence or native approval tools. Native restricted mode and wrapper checks are not an OS sandbox.

For model interpretation, use `/image --compare "before.png" "after.png" -- Explain the visual changes` in a ready image-capable provider session. This explicitly sends images to that provider; `/image --list` and `/image --inspect PATH` remain local. Model responses and a completed turn do not verify artistic correctness.

`python scripts/verify-tmux-startup.py --rust-provider --craft-anything` exercises local comparison and denied/approved report writes through the terminal review controls. It requires the installed Craft Anything CLI and Pillow, without a model account.

## TextureCraft painting and textured assets

Use `/app new texturecraft painter`, then `/app schema texturecraft`. The headless helper creates projects on built-in meshes, paints strokes, adds/edits fill and paint layers, selects layers, undoes/redoes edits, saves `.tcraft` projects, exports PNG texture maps, and exports a GLB with embedded textures. Every call requires review. Rust validates the restricted schemas and workspace paths before review and again before dispatch; native read/write roots are configured but are not an OS sandbox.

Submit each request individually and review it:

```json
{"tool":"project_new","arguments":{"name":"PaintCheck","mesh":"cube","resolution":128}}
{"tool":"paint_stroke","arguments":{"points":[[600,400],[640,400],[680,400]],"viewport":[1280,800],"color":"#ffc45d","size":20,"hardness":100}}
{"tool":"textures_export","arguments":{"dir":"maps","format":"png","size":128,"padding":"none"}}
{"tool":"project_save","arguments":{"path":"painted.tcraft"}}
{"tool":"mesh_export","arguments":{"path":"painted.glb","format":"glb"}}
```

Painting currently uses the fixed **1280x800** native viewport: X 0..1280, Y 0..800, and 1–128 points. A custom 128x128 probe reported stamps but produced no changed texture pixels; that behavior is unresolved and custom viewports are not exposed. Even in the supported viewport, a stroke can miss the mesh. Check exported images rather than treating a stamp count as proof. Color uses `#rrggbb`; size is 0.1–100, optional hardness 0–100, roughness/metallic 0–1 and height -1–1.

Project meshes are material_ball, sphere, cube, rounded_cube, cylinder, torus, plane and crate. Resolution/export size is a power of two from 128 to 1024. Names use ASCII letters, digits, underscore or hyphen. `command_run` exposes only `layer.add.fill`, `layer.fill.set` for baseColor, `layer.add.paint`, `layer.select` for content, and `edit.undo`/`edit.redo`. Inspect `/app describe command_run`; use actual returned layer IDs rather than assuming IDs. `session_inspect` reports native state.

File paths use workspace-relative forward slashes, with explicit `.tcraft` or `.glb` extensions. PNG exports require an explicit size and padding mode. Existing parents must exist; the final export folder may be created. Existing PNG destinations are checked for links/outside paths, with at most 1024 directory entries. Approved outputs may overwrite existing files. GLB is the only exposed mesh export format and embeds textures; broader formats with sidecar files are not connected.

Save/export before closing. Imports of existing projects, external meshes and image resources, custom viewports, baking, 3D preview rendering, wider layer/mask controls and live editor attachment remain open work. `/image --list maps` browses maps locally; explicit `/image` submission/comparison uses a vision-capable provider. `python scripts/verify-tmux-startup.py --rust-provider --texturecraft` exercises native painting and export with keyboard review, independent decoding and GLB structure checks; Pillow is required and no model account is used.

## MaterialCraft procedural materials

Use `/app new materialcraft material`, then `/app schema materialcraft`. Native workspace read/write roots are configured. Each call is reviewed; Rust validates arguments and resolved file paths both before review and before dispatch. Native root enforcement is not an OS sandbox.

MaterialCraft uses **workspace-relative, forward-slash paths**. A save path is `material.mcraft` or `exports/material.sbs`, not an absolute Windows path. Existing parent folders must be present; `outputs_export` can create its final output folder. Parent traversal, drive/stream colons and backslashes are rejected. Saves require an explicit `.sbs` or `.mcraft` filename. PNG exports require `format:"png"`, `depth:8` and `pattern:"$(identifier)"`; other filename patterns are not exposed. Existing PNG destinations are checked too: linked/outside destinations are rejected, and export directories are limited to 1024 existing entries. Approved exports can overwrite ordinary existing files.

For a first material, submit these requests individually to the selected helper and review them:

```json
{"tool":"graph_new","arguments":{"name":"Wood","template":"wood","size":256}}
{"tool":"outputs_export","arguments":{"dir":"maps","format":"png","depth":8,"pattern":"$(identifier)"}}
{"tool":"package_save","arguments":{"path":"wood.mcraft"}}
```

`graph_new` requires a name, template and power-of-two size from 16 to 1024. Templates are empty, pbr, bricks, stone_tiles, wood, metal_plates, rusty_metal, lava, marble, wicker, fabric and ground. Names/output identifiers use ASCII letters, digits, underscore or hyphen. Export before closing; the headless session itself cannot be resumed.

Custom graphs support `uniform`, `perlin_noise`, `blend`, `levels`, `normal` and `output` via `node_add`, with explicit `params`. Use the actual returned node IDs in `node_connect` and `node_param`; do not guess IDs. `session_inspect` reports current state; `library_list` gives native definitions, including nodes beyond Cof-Ai's supported subset. `/app describe TOOL` is the authoritative restricted argument schema. Colors use `#rrggbb`; numeric and enum values are bounded. The native app still checks compatibility of a parameter with a particular node.

Browse exported maps with `/image --list maps`, then explicitly submit a selected map or comparison to a vision-capable session. Importing existing packages or bitmaps, arbitrary commands, live editor control, 3D preview rendering, wider node coverage and other export formats remain open work. `python scripts/verify-tmux-startup.py --rust-provider --materialcraft` exercises local template creation, reviewed export denial/approval, decoded maps and saving without a model account; it requires Pillow.

## EffectCraft motion graphics

Start `/app new effectcraft animator`, then `/app schema effectcraft`. The Rust adapter configures native workspace read/write roots and reviews each call. It supports new compositions, text/solid/shape layers, transform inspection and animation, undo/redo, project saving and PNG frame rendering. `/app describe TOOL` gives the exact restricted schema. Native roots are not an OS sandbox.

For example, submit each JSON request to the helper and review it:

```json
{"tool":"execute_command","arguments":{"command":"comp.new","params":{"name":"Intro","width":640,"height":360,"duration":2,"frameRate":24}}}
{"tool":"execute_command","arguments":{"command":"layer.newText","params":{"name":"Title","text":"Cof-Ai","size":48,"fill":"#94e2d5","position":[80,180]}}}
{"tool":"set_property","arguments":{"layer":"Title","path":"transform/opacity","value":0,"time":0}}
{"tool":"set_property","arguments":{"layer":"Title","path":"transform/opacity","value":100,"time":1}}
```

Property paths are fixed transform identifiers, not filesystem paths. Supported transforms are position, anchor, scale, rotation and opacity. Optional `time` adds/replaces an animation key. Compositions are bounded to 4096 pixels per side and 600 seconds; colors use `#rrggbb`. No JavaScript, expressions, live editor attachment, arbitrary commands or imported projects are exposed. `open_project` currently accepts only `{"new":true}` to reset the headless project.

Save before closing with `save_project` and an explicit absolute workspace `.ecproj` path. Render a preview with `render_frame`, an explicit absolute workspace `.png` path, `max_side` from 1 to 4096, `inline:false`, and optional `time`. Approved saves/renders can overwrite existing destinations. Export two times and use `/image --compare` for explicit model review; local `/image --list` and `--inspect` do not upload them. Headless helper sessions themselves cannot be resumed. Saved-project imports, effects, video rendering, visual quality and authenticated model authoring remain open work.

`python scripts/verify-tmux-startup.py --rust-provider --effectcraft` exercises real terminal approval/denial, project saving, PNG rendering and independent decoded frame comparison. It requires the installed EffectCraft CLI and Pillow; it makes no model calls.

## FilmCraft integration status

Create a headless FilmCraft helper with `/app new filmcraft movie`, then use `/app schema filmcraft` for the exact supported command parameters. `/app tools`, `/app describe command_run`, `/app audit`, `/app task` and agent-tool delegation work as for the other Craft helpers. Every native operation, including inspection, requires review. Rust validates exact command IDs, fields and values, freezes the request, and rechecks output paths before dispatch.

Supported operations create projects/sequences/color mattes, select a generated source, insert it, inspect state, save `.fcproj` files and export PNG frames. PNG export requires `wait=true` and `audio=false`; native export may create a numbered frame sequence. Width/height are limited to 1920, frame rate to 60, tracks to eight per type and each generated matte to 60 seconds. Output paths must be absolute and inside the workspace; existing outputs may be overwritten after review. These limits do not cap accumulated project duration. Command discovery can list native commands that the adapter does not allow.

FilmCraft has no advertised automation-root launch flags. Cof-Ai starts a fresh headless project, sets its data directory to the workspace, validates the supported explicit file outputs and does not expose imports, project opening, arbitrary commands/batches, presets or live UI. This is not an OS sandbox for the installed app. Those missing workflows remain integration work.

Real hub tests passed for creation, inspection, save, PNG export, denial without writing, outside-path rejection and consumed-approval replay rejection. `python scripts/verify-filmcraft-native.py --run` separately checks a fixed native project's fresh-process reopen and preview; it bypasses the Cof-Ai approval path and is not a replacement for those hub tests. No authenticated model or visual quality test is claimed. Exported workspace PNGs can be explicitly sent to a compatible model with `/image` within that command's limits.

## CapCut status

CapCut 4.6 is detected locally. Native creation/control is **not implemented or verified yet**. Its desktop process exited before exposing usable controls in the restricted test environment. Existing drafts contain personal media and were not modified or used as templates. Verification needs the disposable empty project `CofAi-integration-test` in a normal CapCut session, followed by a native project creation/reopen test. Detection and a successful launcher exit are not proof of editor control.

## Observed verification

Blender 4.2.3 passed the real Rust review/launch test, producing valid `.blend`, PNG and manifest files. The full hub integration test also exercised denial (no output), an approved structured agent-tool call, response delivery and unsupported resume rejection. This verifies application execution, not an authenticated model's ability to author correct scene specifications. The rendered composition has not been visually assessed. The November 10 repeat passed native creation and the hub approval/delegation test; image-viewer access was denied. Retained output and exact evidence are in the [Blender verification record](../../journal/experiments/2026-11-10-blender-creation-check.md).

## Connected ArtCraft helpers

DesignCraft, PhotoCraft, SolidCraft, VectorCraft and PdfCraft now run as persistent headless MCP helpers owned by `cofai-craft-service.exe`. Rust launches the apps, performs MCP initialization/discovery, stores each frozen tool request, consumes its explicit approval once, sends the native call and records its outcome. Python provides the terminal presentation. No global MCP configuration is changed.

Select a workspace containing only the files this creative helper should access, then inside Cof-Ai:

```text
/app new designcraft layout
/app new photocraft image
/app new solidcraft cad
/app tools
/app describe execute
/app schema solidcraft
```

Select the desired helper using Left/Right. It accepts structured native tool requests, not natural-language model prompts. For example, the PhotoCraft helper accepts:

```json
{"tool":"doc_new","arguments":{"width":256,"height":256,"background":"#94e2d5","name":"Cof-Ai artwork"}}
```

Press Tab to review, select Yes or No with the arrows, then Enter. No choice is selected by default. Native calls, including inspection calls, require approval. For longer requests, save this JSON and submit `/app task REQUEST.json`. `/app tools` lists the selected helper's supported tools and `/app describe TOOL` shows the installed app's actual schema. `/app audit` shows the last 256 decision/outcome records for that live helper. Catalogue/audit commands require an idle helper.

Models can discover tools with `{"tool":"@list","arguments":{}}` and retrieve a schema with `{"tool":"@describe","arguments":{"name":"TOOL"}}`; those return cached metadata without invoking a native tool. They then call the real tool with its exact arguments. For delegation:

```text
/tool add image_editor image 20 "Native PhotoCraft helper. Input is JSON with tool and arguments. Discover with @list and @describe; use native schemas and absolute workspace paths. Every native call needs human approval. Inspect artifacts before claiming completion."
/tool grant PARENT image_editor
```

API parents can use the grant on their next turn. For a new ACP parent use `/agent new opencode maker --tools image_editor`. Existing CLI parents need their native MCP setup using `/tool bridge PARENT`; a grant alone does not configure an existing CLI. See [agent tools](agent-tools.md). The 20-call limit includes metadata requests. A helper session's document state is shared by its explicitly authorized callers, so use separate helpers/workspaces when isolation is needed.

### Boundaries and outcomes

- DesignCraft, PhotoCraft and SolidCraft use their native automation-root controls. FilmCraft has the separate creation-only adapter described above. Other discovered Craft CLIs are not connected yet.
- DesignCraft and PhotoCraft receive explicit automation read/write roots; SolidCraft receives `--headless --allow-path`. Cof-Ai additionally checks explicit `path`, `file`, `dir` and `directory` values against the workspace before review and again before execution. File paths must be absolute and their parent must exist. The apps enforce their own file-root rules; this is not an OS sandbox.
- Only a supported subset of native tools is exposed. Live UI control, arbitrary scripts, server-initiated sampling/actions, and application configuration tools are excluded. Generic command tools are limited to editing primitive families. An app's command catalogue may describe commands outside Cof-Ai's supported subset; those are rejected when staged.
- Unlike the Blender create-only bridge, Craft tools can edit or overwrite workspace files. Review the full arguments, particularly save/export paths. Closing a helper discards unsaved in-memory state. Save to the native format first; start a new helper and explicitly reopen that file to continue. `/save-session` does not serialize these application sessions.
- Review expires after 300 seconds; a native request has a 300-second deadline. A timeout/transport failure has an uncertain outcome and stops the connection without retry. Cancel while awaiting review withdraws it. Cancel during execution closes the connection and cannot prove that writes were rolled back.
- A native tool error stops the helper turn without discarding its document. Oversized text results are explicitly omitted, not silently truncated or labeled successful. Binary preview blocks are omitted from the transcript with metadata; export to files for visual review. Larger-than-transport-limit messages stop the connection. A native response is evidence of that call, not proof of the whole task.

### Repeatable verification

From the project root in PowerShell:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build-rust-backend.ps1
python scripts\verify-craft-native.py --run
```

`--run` authorizes the bundled local fixtures only. `--app designcraft`, `--app photocraft` or `--app solidcraft` or `--app vectorcraft` selects one. The verifier creates a fresh `.tools/craft-native-*` directory, retains native files, exports and `report.json`, checks explicit denial/replay/path rejection, closes the app, then reopens the saved file in a fresh session and checks its content. The report is local evidence, not an authenticated provider-startup report for `/verify-report`.

Observed results: a labeled DesignCraft page with 256x256 PNG; a PhotoCraft 128x96 colored native document and PNG; a SolidCraft 20x10x5 mm box, 1000 mm3 measured volume and STEP export. All survived fresh-session reopening. The hub integration also passed agent-tool delegation, keyboard review/denial, and saving the same document after an invalid request. No paid model was used. Visual composition and authenticated parent-model behavior remain separate checks.



### SoundCraft audio sessions

`/app new soundcraft audio` opens a separate headless engine scoped to the selected workspace. `/app tools`, `/app describe TOOL` and `/app schema soundcraft` explain the callable interface. Every native call requires review. Supported tools are `new_session`, `inspect_session`, `open_session`, `save_session`, `import_audio`, `bounce_mix`, `list_commands` and a restricted `execute` tool.

Use absolute workspace paths for imports, `.scraft` saves and mix exports. `import_audio` returns an `imported` list containing the created track ID. Select it with `execute` arguments `{"command":"edit.select","params":{"tracks":[ID]}}` before applying `mix.volume` or `mix.pan`. `execute` also permits `edit.undo` and `edit.redo`; other commands and batches are rejected. No live app attachment, playback/recording or plugin-management commands are exposed. Native file roots constrain file access but are not an OS sandbox.

A small workflow is: create a session; import audio; select the returned track; set its volume; save; export a mix with `bounce_mix` using `path`, `format`, `bit_depth`, `start`, `end` and `normalize`. Consult each live schema before sending arguments. Export success and numeric audio checks do not establish listening quality.

`python scripts/verify-soundcraft-native.py --run` authorizes a generated quarter-second tone fixture in a new artifact directory. It tests denial, forbidden commands, outside paths, import/mix/save/fresh reopen/export, non-silent PCM output and source preservation without model calls. See [SoundCraft verification](../../journal/experiments/2026-11-10-soundcraft.md).

SoundCraft `/app describe execute` now exposes Cof-Ai's five-command enum in its input schema, preserving the underlying native schema constraints. Agents should use this scoped description when planning commands; the native command listing can include commands Cof-Ai does not permit.

FilmCraft `/app describe command_run` now returns the seven supported command alternatives and their required parameters, composed with the native schema. Use this scoped schema when planning creation/save/export calls. File containment and UTF-8 byte limits remain enforced by Rust, and every call still requires review.


### WordCraft document creation

Use `/app new wordcraft writer` to create a separate headless document helper in the selected workspace. `/app tools` and `/app describe TOOL` expose its native schemas. Supported tools are `new_document`, `open_document`, `save_document`, `type_text`, `select_text`, `get_text`, `inspect_document`, `render_page` and `list_documents`. Generic execute/batch and desktop UI controls are not connected.

A document workflow is: `new_document` with `template: "blank"`; `type_text` with the text and optional `paragraphs: true`; select existing text with `select_text`, then call `type_text` to replace that selection. Use `save_document` with an absolute workspace path; the extension chooses the output format. DOCX, PDF and PNG were exercised locally. Reopen DOCX with `open_document` and inspect body content with `get_text`. All native calls require review, including saves that can overwrite existing files. Read/write roots constrain native file access; they are not an OS sandbox.

The creation test verified edited text inside the DOCX XML, a fresh-process reopen, a denied save producing no file, and PDF/PNG signatures. It did not verify layout visually or exercise an authenticated parent model. See [WordCraft evidence](../../journal/experiments/2026-11-10-wordcraft.md).

If a native helper reports a malformed response with an unknown outcome, Cof-Ai closes that native connection and refuses further actions. Inspect the affected artifacts before deciding whether to start a fresh helper or submit another operation; the error does not prove that the earlier action did nothing.


### CADCraft drawing creation

`/app new cadcraft engineer` starts a headless drawing helper with its settings folder disabled. `/app schema cadcraft` summarizes the supported operations; `/app describe execute` gives the exact command alternatives and bounds. `execute` accepts only `line`, `circle`, `rectang`, `text`, `undo` and `redo`, each with closed parameters. Lines accept 2–256 XY points; coordinate magnitudes are bounded to 1,000,000. Radius/height must be positive and at most 1,000,000; text is limited to 4,096 characters. Undo/redo requires count 1–100.

`new_drawing` accepts an optional metric boolean. `inspect_drawing` requires limit 1–1000 and optionally entities. `save` requires an explicit absolute workspace `.dxf`, `.svg` or `.png` path. Every call requires review, and an approved save may overwrite an existing workspace file. There is no script/command-line gateway, arbitrary execute command, drawing import or live-app connection. Native file roots are not advertised; wrapper checks are not an OS sandbox.

Hub tests verified schema-valid geometry/text, undo/redo, rejection of unsupported commands and outside paths, denied save without output, DXF label content, parsed SVG and PNG signature. `python scripts/verify-tmux-startup.py --rust-provider --cadcraft` also passed keyboard review, save denial/approval, SVG/PNG export, local preview inspection and cleanup. A separate native discovery probe reopened its own saved DXF, but opening drawings is not exposed by this helper. Visual precision, broader CAD operations and live-model use remain unverified. Save the drawing before closing the helper.

### LightCraft image development

`/app new lightcraft photo` starts an in-memory headless photo helper. `/app schema lightcraft` explains limits; `/app describe TOOL` gives the restricted schema. Import 1–8 workspace PNG/JPEG files per call using `{"paths":["ABSOLUTE-PATH"],"mode":"add"}`. Files must be regular files no larger than 32 MiB each, with at most 64 imported references per session. Folder import, move/copy modes, generic commands, presets and external photo-library integration are not exposed.

`set_develop` accepts `values` with `light.exposure` from -5 to 5 and `light.contrast`, `light.highlights`, `light.shadows`, `light.whites`, `light.blacks` from -100 to 100. `export` requires an absolute workspace `.png` path, `format:"png"` and `longEdge` from 1 to 4096. Dedicated inspection, control listing and photo selection tools are available. Every native call requires review. Existing approved output files can be overwritten; choose a distinct output path to preserve originals.

Edits are held in memory: export before closing. Persistent library restoration is not connected. The app advertises no automation file roots; Rust validates arguments and explicit file paths and rechecks recorded input paths before subsequent calls. These checks are not an OS sandbox or a guarantee against all native-app filesystem behavior.

The 64-reference limit counts approved imports when dispatched, including unsuccessful imports; denial does not consume it. Start a new helper if that limit is reached, exporting any edits you need first.

Native Hub verification covered denial without output, import, exposure editing, decoded before/after pixel brightness, PNG size and source preservation. `python scripts/verify-tmux-startup.py --rust-provider --lightcraft` also passed import, reviewed export denial/approval, decoded exposure change, local image inspection and cleanup through the actual terminal. Visual quality, raw files, persistence, other controls/formats and live-model authoring remain unverified. The opt-in tests use Pillow for independent pixel decoding (`agent-cli[test]`).

### FigCraft design files

`/app new figcraft designer` starts a headless design helper with native automation read/write roots set to the workspace. Dedicated tools cover layer creation/property changes, document/node inspection, selection, text replacement, undo/redo, open/save and export. Generic commands/batches, pointer/keyboard control, live attachment and variable sidecar overrides are not exposed.

Use `/app describe TOOL` for the restricted schema. Styling supports scalar fields such as fill/stroke colors, position/size, opacity, font fields and layout values; nested paints/effects and array-valued styling are not connected. `create_node` with `type: "vector"` accepts bounded SVG path data such as `M0 0 L100 0 L50 80 Z`. This drawing data is distinguished from file paths. File paths, including a string `document` selector, must be absolute and inside the workspace. Nonnegative numeric document IDs are also accepted. Rust checks the file arguments before review and again before dispatch. Native roots are not an OS sandbox.

Verified: vector and text creation, rejected outside document paths, denied save with no file, native save, fresh-process reopen and PNG export. `python scripts/verify-tmux-startup.py --rust-provider --figcraft` also passed actual terminal review for SVG/text creation, denied/approved save, PNG export and local inspection. These are content/signature checks; visual fidelity, broad imported-file support, other exports and live-model authoring remain unverified. Use bounded `depth` and `maxBytes` when inspecting large designs; oversized responses can exceed Cof-Ai's transport or transcript limits.

### DeckCraft presentations

Use `/app new deckcraft presenter` to start a headless presentation helper. Dedicated tools support new/open/save, document and slide inspection, adding slides/shapes/text boxes, replacing shape text, inserting pictures/tables/charts and exporting. `/app describe TOOL` returns the installed native schema. Arbitrary commands/batches, UI control, keyboard/pointer simulation and live-app attachment are not exposed.

The Rust service starts DeckCraft with the selected workspace as its native automation read/write roots. Explicit file paths must be absolute and inside that workspace; every native call requires review. These controls are not an OS sandbox. Native exports can overwrite approved workspace files.

Verified through the Hub: slide/title/body and shape creation, workspace picture insertion, denied save with no file, PPTX text/media presence, fresh-process reopening and PNG export, source-image preservation, outside-workspace path rejection and excluded control tools. A second slide's table content and chart title also survived save/reopen. Chart-render fidelity, other export formats and visual layout remain unverified. PNG export can feed `/image --inspect` and explicit model review; a model needs image support, and no image is sent automatically.

`python scripts/verify-tmux-startup.py --rust-provider --deckcraft` runs disposable slide/image creation, denied/approved PPTX save, PNG export and local inspection through the real keyboard review panel. It uses no model account. This checks file contents and workflow behavior; inspect the slides visually before treating the design as finished.

### GridCraft workbook creation

`/app new gridcraft sheet` starts an isolated headless workbook engine. `/app schema gridcraft` lists Cof-Ai's limits, and `/app describe TOOL` exposes the native schema combined with the wrapper's allowed argument names and required fields.

This adapter supports creation, inspection, cell/range reads and writes, and explicit exports. It does not open imported workbooks or expose arbitrary commands, live UI, or general formula evaluation. GridCraft's documented MCP interface does not advertise automation file roots. Rust therefore limits this adapter to creation primitives and checks every explicit export path; this is not an OS sandbox.

Use cells A1 through IV10000. A read range must be finite and contain no more than 10,000 cells. `write_range` takes a single top-left cell and a 2-D `values` array, at most 10,000 cells total. `set_cell` takes `cell` and `input`. Formula input supports arithmetic, same-sheet cell references, bounded ranges, SUM/AVERAGE/MIN/MAX/COUNT/ROUND/ABS and TRUE/FALSE. Quoted strings, cross-sheet/external references and other functions are not connected. Avoid spaces around the colon in formula ranges. Text values are limited to 4,096 UTF-8 bytes, with the existing overall native request limit also applied.

`save_workbook` requires an absolute workspace path with xlsx/csv/tsv/json/pdf/html extension; the parent directory must exist. Every call still requires review. The native test exercises XLSX formula storage and CSV computed values; other output formats, imported-file fidelity and visual spreadsheet layout are not verified.

`python scripts/verify-tmux-startup.py --rust-provider --gridcraft` exercises workbook creation, data/formula entry, denied/approved XLSX save and CSV calculation through actual terminal review. The installed-wheel variant also passed; see [terminal evidence](../../journal/experiments/2026-11-10-gridcraft-tmux.md). No model calls are made.
