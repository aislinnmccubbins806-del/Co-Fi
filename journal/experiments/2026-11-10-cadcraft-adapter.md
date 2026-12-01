# Reviewed CADCraft creation adapter

Added Rust command-specific schemas and fixed-vocabulary validation for line, circle, rectang, text, undo and redo, plus new_drawing, bounded inspect_drawing and explicit DXF/SVG/PNG save. The schema matcher evaluates only the internally generated vocabulary, not user-supplied schemas. The headless native process uses an empty settings directory option (documented as disabled). No script/command-line gateway, arbitrary execute, drawing import or live connection is exposed.

Shared Rust path checks apply at staging and dispatch; command arguments are also revalidated before dispatch. Native CADCraft advertises no automation roots, so these checks do not constitute an OS sandbox. Native semantic errors remain authoritative.

Fixed a compile error in the initial JSON schema macro expression before running tests. Focused Rust CAD validation passed and release Craft service rebuilt offline. All thirteen native Craft hub tests passed in 28.958 seconds. The new test validates exposed schemas and creates a line, circle, rectangle and text, exercises undo/redo, inspects the label, denies a save with no file, saves DXF with the label present, parses SVG and checks PNG signature. Unsupported script/open commands, negative radius and outside save paths are rejected.

Updated discovery, Caffie guidance, `/app schema cadcraft` and manuals. Terminal, human visual precision, broader CAD features and authenticated model authoring remain unverified. Previous native discovery's fresh-process reopen is separate evidence; this helper deliberately does not expose imports without a suitable file-access contract. Existing wheels predate CADCraft.

Terminal follow-up: added `--cadcraft` and ran `python scripts/verify-tmux-startup.py --rust-provider --cadcraft`. Real tmux guided Caffie fixture setup, native rectangle/circle/text creation, save denial with no file, approved DXF save with label check, SVG parsing, PNG signature/local inspection, helper close, setup cancellation, quit, session removal and temporary-project cleanup all passed. No model account was used. A bounded review of the fixed CAD schema matcher was requested separately before release packaging.

The independent bounded review completed with no concrete defect found. It checked closed nested arguments, command allowlisting, geometry/text/count bounds, save extensions, stage/dispatch workspace checks and single-use approval. The reviewer did not edit files or independently rerun tests. Native export behavior and absence of automation roots remain app trust limitations.
