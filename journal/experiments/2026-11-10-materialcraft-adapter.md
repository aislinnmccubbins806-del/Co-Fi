# MaterialCraft procedural materials

Discovery found the installed executable at `C:/Program Files/MaterialCraft/materialcraft-cli.exe`, rather than the newer ArtCraft subdirectory. Native help advertises headless MCP with `--read-root` and `--write-root`. Its file arguments use workspace-relative forward-slash paths. Catalogue, node definitions and probe results are saved under `.tools/materialcraft-discovery-l1qgwnpu`.

The native probe created an empty 64x64 graph, added a uniform node and output node, connected them, exported a cyan map, changed the color and exported an amber map. Independent Pillow decoding confirmed different pixels. The package saved and reopened in a fresh process. This directly verifies native reopening of the generated package, not imports through Cof-Ai.

The Rust adapter exposes graph templates, library/state inspection, six editable node types (uniform, perlin_noise, blend, levels, normal, output), connections, bounded literal parameter edits, explicit .sbs/.mcraft saves and 8-bit PNG map exports. Native read/write roots are configured. Relative paths are resolved only for checking; original frozen requests are dispatched unchanged. Staging and dispatch both validate arguments and containment. Graph sizes are powers of two from 16 to 1024. Identifiers exclude path characters and the export filename pattern is fixed to $(identifier).

Independent review found no concrete approval/path bypass and noted that directory-only checking would rely on native enforcement for linked generated filenames. Rust now checks existing PNG destinations as well, rejecting links and outside targets, after confirming directory containment and with a 1024-entry enumeration cap. A second bounded review found no new actionable issue. No filesystem root guard is claimed to be an OS sandbox; live symlink behavior was not exercised on this Windows environment.

Native hub integration passed all six node types, connections, state discovery, parameter editing, both package save formats, denied export with no directory created, repeated export to existing ordinary files, decoded color changes, nonuniform normal-map pixels, and rejection of traversal/absolute paths, unsupported imports/commands, custom filename patterns, oversized graph requests and oversized directory enumeration.

Real tmux passed with `python scripts/verify-tmux-startup.py --rust-provider --materialcraft`: fixture Caffie setup, native wood-template creation, keyboard export denial/approval, decoded 64x64 map variation, package saving, local image browsing, setup cancellation, quit, session removal and temporary-project cleanup. No model account was used.

Help, Caffie's connected-tools guide, the CLI reference and creative-app manual are updated. Existing wheels need rebuilding. Open work includes package/bitmap imports, 3D previews, wider node coverage, other output formats, native UI control, authenticated model authoring and visual review.

Regression: all fifteen installed Craft hub integration tests passed (27.497 seconds), including the preceding EffectCraft adapter and all existing helpers. The Rust library suite passed 73 tests with one normal-profile credential test ignored. This is not a fresh run of every Python module or Rust binary test. The Craft service was rebuilt offline with one build job.
