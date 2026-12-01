# Version-matched native build prerequisites

Attempted a bounded download of the official PdfCraft v0.21.1 source archive to `.tools/pdfcraft-v0.21.1-source.zip`. Connection to codeload.github.com failed; verified that no output archive exists. Previous Git retrieval also could not connect. No retry of native document mutation occurred.

The web reader could inspect the tagged Cargo manifest and path validator. The tag declares package version 0.21.1 and minimum Rust 1.95, with pinned external Git dependencies. Local rustc and Cargo both report 1.94.1; only the stable Windows MSVC toolchain was found. Therefore a source archive alone is insufficient for the full native rebuild: compatible toolchain/dependencies are also required. This does not affect the seven passing isolated standard-library repair tests.

Tagged source evidence:
- https://raw.githubusercontent.com/storytold/pdfcraft/v0.21.1/Cargo.toml
- https://raw.githubusercontent.com/storytold/pdfcraft/v0.21.1/crates/automation/src/file_access.rs

Updated the repair README with the exact version and acquisition/build requirements. No third-party source was vendored, no compiler requirements were lowered, and no installed app or permissions were modified. Native integration remains incomplete. The requested GitHub backup still awaits the repository URL; no login state is assumed.
