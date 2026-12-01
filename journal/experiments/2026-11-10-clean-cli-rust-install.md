# Fresh editable installation with Rust services

Command: `python scripts/verify-clean-cli-install.py --run --with-rust`

Passed in `.tools/clean-cli-install-7g6nsta2/report.json`. The verifier copies source, shared templates, launcher and seven already-built Rust executables into a separate checkout, builds an editable wheel with installed host tooling, and installs it offline into a fresh virtual environment. User site packages, inherited Python import paths, and the explicit Rust-provider environment override are disabled for runtime checks. Local application data is isolated.

Evidence: installed entrypoints and copied launcher help run; role templates load from the copied checkout; init/sweep/next-quest/export leave the fixture project unchanged. A real Hub selects the copied Rust provider service automatically, reports the copied command backend through `/doctor`, and starts no provider sessions during diagnosis. `/role create install-guide caffie` persists through the native backend and is read back after reopening the Hub. The copied provider service launches a local ACP fixture and completes initialize/session-new without a model prompt. The copied Rust image executable returns the exact preview PNG bytes.

The check uses existing host Python/build tooling and prebuilt native executables. It does not prove standalone-wheel packaging, clean-machine Rust compilation, game installation, authenticated provider access or portability to another OS. The creative, YouTube, pixel-art and MCP binaries are copied but not exercised by this specific test. Broader verification remains necessary.
