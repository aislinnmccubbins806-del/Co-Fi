# ArtCraft shortcut and installed PdfCraft version

Followed the user-supplied Desktop ArtCraft Launcher shortcut. Windows shortcut inspection returned an empty target in this environment but a working directory of `C:\Users\aisli\AppData\Local\Programs\ArtCraft Launcher`. Inspection there confirmed `artcraft-launcher.exe` and NOTICE, with no source files.

The native PDF executables are installed under `C:\Program Files\ArtCraft\PdfCraft`. The CLI's Windows FileVersion and ProductVersion both report **0.21.1**. This is stronger version evidence than the launcher release cache, which reports a stale v0.15.0 entry; cached installer logs also refer to older 0.18.1/0.19.0 versions. Do not select source solely from those stale cached versions.

Checked the launcher install, app install, and relevant ArtCraft launcher data/download directories for Cargo manifests, Rust source and source archives. No PdfCraft source checkout or source archive was found in those locations. Cached PDF downloads consist of installer logs, not an available source package. Did not open the launcher's instance token or user PDF documents, run installers, or modify the installed application.

The original Rust repair remains a separately tested candidate. Native integration should start from source matching the intended 0.21.1 build (or an explicitly selected replacement revision), then produce an isolated rebuilt binary and run the real workflows. Finding the binary location is not evidence of a deployed fix.
