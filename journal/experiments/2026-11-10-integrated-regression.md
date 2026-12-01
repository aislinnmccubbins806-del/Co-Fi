# Integrated regression after Rust default and image comparison

The full current Python integration suite ran 619 tests in 158.822 seconds: 618 passed, one skipped, no failures. Command: `python -m unittest discover -s agent-cli/tests -q`, with `PYTHONPATH=agent-cli/src` and native integration variables enabled:

- `COFAI_RUST_BACKEND_TEST`: built release command core
- `COFAI_RUST_PROVIDER_TEST`: built release provider service
- `COFAI_PIXEL_ART_TEST`: built release terminal art executable
- `COFAI_CRAFT_TEST=1`, `COFAI_BLENDER_TEST=1`, `COFAI_YOUTUBE_TEST=1`
- `COFAI_OPENCODE_TEST`: project-local installed OpenCode executable

The aggregate quiet output does not identify the skipped test by name. Directory symlink availability is a known environment-dependent skip in this suite; do not infer cross-platform or directory-symlink coverage from this passing aggregate. Native Windows junction checks ran successfully in the Rust suite.

The offline Rust suite (`cargo test --locked --offline --manifest-path agent-cli/rust-command-core/Cargo.toml --quiet`, with the project target directory) passed 116 tests with one explicitly ignored normal-Windows-profile credential-encryption test. The ignored test remains a release verification gap.

All nine custom-engine tests passed in 19.785 seconds (`python -m unittest discover -s game/custom_engine/tests -q`, `PYTHONPATH=agent-cli/src;.`). These include deterministic platforming, double jump, Tk/assets and the local companion Workbench workflow.

No authenticated model prompt, paid Claude test or YouTube network publication was requested by these runs. OpenCode integration exercises local startup/restoration; native creative integrations use disposable artifacts. These results cover the recent image comparison, native transport default, shutdown, role and command changes together. They do not establish authenticated permission/tool callbacks, visual artifact quality, Google OAuth/publication, clean-machine packaging, other operating systems or completion of the remaining creative adapters.
