# Standalone CLI wheel with native services

Replaced checkout-relative runtime lookups with a central resolver. Source runs use canonical repository files; installed wheels use package-local resources and native executables. Applied to role templates, command core, pixel art, provider transport selection and `/transport rust`, API-provider registration, OpenCode discovery and Blender bridge/example paths. Installed OpenCode discovery no longer interprets site-packages parents as a checkout.

A setuptools build hook copies canonical resources without maintaining duplicate source versions. `COFAI_BUNDLE_NATIVE=1` bundles all seven prebuilt Rust binaries and produces a platform-specific Python-3 wheel. Fresh build directories prevent stale native artifacts from entering a pure wheel. Added `cof-ai` and `coff-ai` console entrypoints alongside `cof-ai-hub`.

`python scripts/verify-clean-cli-install.py --run --with-rust --wheel` passed in `.tools/clean-cli-install-52t1_usd/report.json`. The copied source was moved away before checking imports, templates, commands, native role persistence, doctor, Rust fixture startup and image bytes. The installed native path was required to be under the new virtual environment. Both new command aliases passed `--help`. Wheel inspection confirmed seven executables, three resource files, `Root-Is-Purelib: false` and `Tag: py3-none-win_amd64`.

141 focused source tests passed after updating an OpenCode fixture that patched the old module-relative lookup. New resolver tests cover source and site-packages layouts. No models or network APIs were called. Third-party app/provider installation, game packaging, other operating systems, clean-machine prerequisites and authenticated workflows remain unverified.

The editable-source installation was also rerun after these changes: `.tools/clean-cli-install-bd1xsklt/report.json` passed all 14 checks, including the copied source launcher and both console aliases. The standalone-wheel report contains 13 passed checks (the source-only launcher is intentionally excluded there).
