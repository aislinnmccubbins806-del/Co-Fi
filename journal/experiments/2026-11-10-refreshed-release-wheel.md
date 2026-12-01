# Refreshed release wheel and installed terminal checks

`python scripts/verify-clean-cli-install.py --run --with-rust --wheel` passed all 16 checks. Artifacts are in `.tools/clean-cli-install-sqwi63og`, including `report.json`, the wheel and isolated installation. The copied Python source was moved away before testing installed behavior.

Coverage: offline installation, interpreter isolation, companion/hub/cof-ai/coff-ai entrypoints, game help and asset frames, installed code/templates, project init/sweep/quest/export, Rust role persistence/doctor/provider startup/image packaging, local image metadata inspection without binary output, and the installed game's companion workflow. All seven packaged native binaries match current release binaries by SHA-256; separate evidence is `native-hashes.json`.

The verifier now checks the wheel's exact native binary set and hashes before installation, recording them in future reports. This new persistent check was exercised against the built wheel after the full install run; it was not part of that run's original report.

`python scripts/verify-tmux-startup.py --installed-python .tools/clean-cli-install-sqwi63og/checkout/.venv/Scripts/python.exe --rust-provider --images --codex-images --layout` passed. No Python source or native binaries were copied into the terminal workspace. Checks covered guided Caffie setup, four layouts, local inspection without provider prompts, exact ordered ACP/Codex image inputs and comparison rejection, full review detail access and explicit denial, setup cancellation, quit, session removal and cleanup.

This refresh includes the recent creative-service and image changes. It uses the host's existing Python/Tk, Git Bash and tmux, and local protocol fixtures rather than authenticated models. It is not a clean-machine certification, visual review, native app installation bundle or proof of live model vision. Account-dependent and remaining roadmap requirements stay open.

## DeckCraft and Caffie refresh follow-up

Rebuilt after adding DeckCraft and fixing stale-helper grants. The newer artifact is `.tools/clean-cli-install-kll47kz2/wheels/cof_ai_companion-0.1.0-py3-none-win_amd64.whl`; all 16 installation checks passed, and `report.json` now includes seven verified native hashes. The packaged `caffie_tools.py` and `creative_apps.py` also match current source bytes.

Ran the stale-helper regression using that installation's isolated interpreter and bundled Rust command core: passed, including disconnected/error exclusion and explicit recovery refresh. The test definition was loaded from the source test file, while an assertion confirmed `companion_cli` was imported from the installed environment.

Ran real tmux with `--installed-python .tools/clean-cli-install-kll47kz2/checkout/.venv/Scripts/python.exe --rust-provider --deckcraft`. Installed preflight, guided Caffie fixture setup, native slide/image creation, denied/approved PPTX save with title/media checks, PNG export, local image inspection, setup cancellation, quit, session removal and temporary-project cleanup passed. No CLI source or native executables were copied into the terminal workspace. This supersedes the DeckCraft/Caffie notes about missing release packaging, but not the remaining live-account, visual or clean-machine verification gaps.

## FigCraft and LightCraft release follow-up

The newer `.tools/clean-cli-install-mxl2n0s9` artifact includes FigCraft and LightCraft. All 16 fresh-install checks passed, with seven native hashes verified and recorded in `report.json`. The full offline Rust suite passed 123 tests with the normal-profile credential check still explicitly ignored.

Ran `python scripts/verify-tmux-startup.py --installed-python .tools/clean-cli-install-mxl2n0s9/checkout/.venv/Scripts/python.exe --rust-provider --figcraft --lightcraft`. Both installed native workflows passed: LightCraft import, denied/approved export, decoded exposure increase and source preservation; FigCraft SVG/text creation, denied/approved save and PNG export. Both passed local image inspection. Guided Caffie fixture setup, helper switching/closing, setup cancellation, quit, session removal and temporary-project cleanup also passed. No source/native services were copied into the terminal workspace and no model account was called.

The packaged adapters now have installed terminal evidence. Third-party applications and existing Python/Tk/Git Bash/tmux are host prerequisites; persistent LightCraft libraries, human visual review, live-model authoring and other release checklist gaps remain open.
