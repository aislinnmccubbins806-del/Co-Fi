# Original native path-repair candidate

Continued the requested native PdfCraft repair. Wrote an original, standard-library-only Rust resolver in `scripts/native-repairs/pdfcraft/scoped_path.rs`, kept separate from Cof-Ai's production services and the installed third-party executable. No upstream source was copied into it.

An initial test exposed Windows returning NotFound for a child beneath an existing regular file. Corrected the candidate to require a verified directory before accepting a missing write tail. Added upfront Windows device/alternate-stream/name checks and rejection of all parent traversal before lookups, including a missing/../ tail.

Seven isolated Rust tests pass. Coverage includes direct root resolution without ancestor lookups, denied descendant resolution, reads versus missing outputs, file-as-directory rejection, root replacement, canonical target escapes, foreign namespaces, reserved Windows names, and actual escaping/dangling Windows junctions. These tests establish resolver behavior only, not PdfCraft integration.

The added missing/../ regression initially constructed its input with PathBuf::join on a verbatim Windows root, which normalizes away that traversal before the guard receives it. Corrected the fixture to construct the raw path and assert a ParentDir component exists. All seven tests then passed again; the intermediate failure was a fixture construction error, not evidence that the guard accepted a received traversal component.

A bounded independent implementation review found no actionable defect. It confirmed that checks precede filesystem access and that root and descendant resolution preserve containment. Case aliases and UNC paths remain conservatively unsupported, and path-based validation does not prevent concurrent replacement races.

The adjacent README documents the native integration contract: preserve both read/write roots and any general-root intersection, use the resolved return path for native operations, build an isolated binary, then rerun creation/save/export/reopen and negative scope tests. The installed PdfCraft directory has only binaries; Git cannot retrieve its source in this environment. Asked for the path of any existing local source checkout. No native failure is marked fixed yet, and no permissions or confinement flags were weakened.

GitHub backup preparation is separate: Git is installed, the project has no .git directory, and no commit identity is configured. Credential Manager could not access its Windows store, so account login is unknown. Updated .gitignore for local runtime artifacts and environment secrets; no repository was initialized or pushed and no tokens were read.
