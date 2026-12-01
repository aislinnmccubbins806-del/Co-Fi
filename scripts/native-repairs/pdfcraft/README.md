# PdfCraft path-resolution repair candidate

`scoped_path.rs` is independently written Rust code, not copied PdfCraft source. It is a **candidate for a native repair**, not a replacement PDF engine, a deployed adapter, or proof that the installed PdfCraft failure is fixed. It is not bundled into the Cof-Ai wheel.

## Problem and intended behavior

In the current restricted process, the workspace can be resolved directly but resolution of `C:\Users\aisli` returns access denied. The installed PdfCraft rejects in-workspace reads and saves. Direct native MCP calls reproduce the problem without Cof-Ai's adapter. Its published path-checking approach visits ancestors outside the selected workspace.

The candidate starts at an already selected canonical workspace root. It revalidates that root, accepts only targets whose components begin with it, and resolves existing descendants while enforcing containment. Missing output tails are allowed only beneath an existing directory. Read targets must exist. Parent traversal, foreign namespaces, device names, alternate streams, inaccessible descendants, dangling links and links escaping the root are rejected.

The candidate changes no ACLs, requests no elevation, and grants no access outside the selected workspace. It deliberately supports local Windows disk roots, not UNC shares. It rejects some aliases/case spellings conservatively. This is a path-based check, not protection against another process replacing files between validation and open.

## Run isolated tests

From the Cof-Ai repository root in PowerShell:

```powershell
rustc --edition=2021 --test scripts/native-repairs/pdfcraft/scoped_path.rs -o .tools/pdfcraft-scoped-path-tests.exe
if ($LASTEXITCODE -eq 0) { & .tools/pdfcraft-scoped-path-tests.exe }
```

Tests cover denied ancestor lookups, directory-versus-file output parents, missing reads, traversal, sibling prefixes, canonicalization errors, root replacement, resolved escapes, Windows device spellings, and actual Windows junction escapes/dangling junctions. The junction test uses only test-owned temporary directories and removes the junction itself before fixture cleanup.

## Native integration still required

1. Obtain a buildable PdfCraft source checkout matching the intended binary, with its required build dependencies. Do not treat latest upstream source as proof of the installed binary's exact implementation.
2. Preserve the native read/write scope selections. Replace the faulty ancestor-walking resolution at its shared native path-resolution boundary with workspace-anchored resolution. Retain other input checks, maximum file limits and atomic writes.
3. Use the resolved return path for the actual native operation. Merely checking it and then opening the original user string is not the intended integration. If both a general root and separate read/write roots are configured, enforce their intersection; neither may widen the other.
4. Build an isolated executable under the workspace. Do not overwrite the installed app automatically or disable its confinement flags to make tests pass.
5. Run native creation/save/export/reopen and image-page tests against that build, along with denial, outside-root, missing-file, junction and source-preservation checks. Then run the Cof-Ai integration and actual terminal-review checks against that explicit executable.
6. Only after those pass, record a deployable artifact and offer the replacement integration for use. Keep the installed application's failures open until this happens.

The installed directory currently supplies binaries but no source checkout. Git source retrieval is unavailable in the current environment. A local source-checkout path is therefore the next required integration input; no user test is required to establish the already reproduced failure.

Following the Desktop ArtCraft Launcher shortcut confirmed the launcher at `C:\Users\aisli\AppData\Local\Programs\ArtCraft Launcher` and PdfCraft at `C:\Program Files\ArtCraft\PdfCraft`. The installed CLI reports FileVersion/ProductVersion **0.21.1**. The launcher release cache is stale and must not be used as the installed version. No source archive or checkout was found in the inspected installation/download directories.

### Version-matched build prerequisites checked November 30

- Source tag: [v0.21.1](https://github.com/storytold/pdfcraft/tree/v0.21.1).
- Official source archive: `https://codeload.github.com/storytold/pdfcraft/zip/refs/tags/v0.21.1`.
- The [tagged Cargo manifest](https://raw.githubusercontent.com/storytold/pdfcraft/v0.21.1/Cargo.toml) declares Rust **1.95** minimum and several pinned Git dependencies. Current local rustc/Cargo report **1.94.1**. The standalone guard compiles with that local toolchain, but this does not prove the full application can build with it.
- The [tagged validator](https://raw.githubusercontent.com/storytold/pdfcraft/v0.21.1/crates/automation/src/file_access.rs) retains the ancestor-walking approach under investigation.

Git and codeload archive retrieval both failed to connect from the execution environment. No archive was created. Integration needs the source/dependencies and a compatible toolchain available to the build environment. Do not lower the application's declared minimum version, remove native confinement, or claim the candidate tests establish a native repair. No installed application or toolchain was changed.
