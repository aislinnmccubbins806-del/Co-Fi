# Installed image investigation workflow

## Latest package after workflow cleanup fix

The later wheel `.tools/clean-cli-install-natyj53y/wheels/cof_ai_companion-0.1.0-py3-none-win_amd64.whl` supersedes the first package below. Its report is `.tools/clean-cli-install-natyj53y/report.json`: all seventeen install checks passed, with seven native hashes and twelve manual hashes matched. The packaged workflow controller separately matched the fixed source byte-for-byte. See [workflow allocation cleanup](2026-11-10-workflow-allocation.md).

Installed tmux passed with `--rust-provider --api --craft-anything --images --codex-images --installed-python .tools/clean-cli-install-natyj53y/checkout/.venv/Scripts/python.exe`. In addition to image/native report checks, this exercised API setup/preview without an external request and an actual bounded helper workflow against the local fixture, stopping after one call at its marker. Quit, session removal and temporary-workspace cleanup completed successfully.

The first combined invocation exposed an overly strict verifier expectation: workflow activity can show `Caffie* [ready]`, with the unread marker. The two relevant readiness assertions now accept the documented marker while still requiring Caffie and ready state. The same combined invocation passed after that verifier correction; the application was not changed to hide unread activity.

## Initial image-investigation package

Built and installed the updated standalone Windows wheel offline in a fresh virtual environment with the copied source moved away. All seventeen install checks passed, including both launch aliases, custom game assets/workflow, project sweep/quest/export, role resources, shipped manuals and Rust service/image checks.

Artifacts:

- Wheel: `.tools/clean-cli-install-izfbngqy/wheels/cof_ai_companion-0.1.0-py3-none-win_amd64.whl`
- Machine-readable install report: `.tools/clean-cli-install-izfbngqy/report.json`
- Installed interpreter: `.tools/clean-cli-install-izfbngqy/checkout/.venv/Scripts/python.exe`

The verifier compared the exact seven-binary bundle and twelve shipped manuals against the build inputs by SHA-256. This wheel includes the seventeenth Craft adapter, Craft Anything, and supersedes the sixteen-adapter wheel for that capability. Installed native apps, providers, model accounts and tmux are external prerequisites, not bundled dependencies. A fresh virtual environment on this Windows host is not a clean-machine or cross-platform certification.

Ran:

```powershell
python scripts/verify-tmux-startup.py --rust-provider --craft-anything --images --codex-images --installed-python .tools/clean-cli-install-izfbngqy/checkout/.venv/Scripts/python.exe
```

Installed preflight confirmed the package location; no application source or native executables were copied into the tmux workspace. Actual terminal checks passed for provider-free manual access, Caffie guided setup, local native PNG comparison, denied/approved Markdown report writes, exact one-of-two-pixel evidence, local image inspection without sending, ordered ACP/Codex single/comparison image bytes, invalid-image rejection without partial submission, setup cancellation and normal quit/session removal. Providers were local protocol fixtures. This is not authenticated model vision or visual-quality verification.

The source adapter's separate regression evidence remains in `2026-11-10-craft-anything-adapter.md`: seventeen native Craft tests, eleven image tests, five Caffie tests, seventy-five Rust library tests passed and one profile-dependent test ignored. No full regression rerun is claimed for this packaging-only continuation.
