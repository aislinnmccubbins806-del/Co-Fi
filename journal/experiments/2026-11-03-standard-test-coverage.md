# Standard test command coverage

The standard Python test scripts previously enabled the Rust command backend automatically but left the built Rust provider service and pixel adapter unconfigured, so relevant tests could be skipped even when artifacts existed. Both Windows and Unix scripts now detect their local release artifacts, preserve explicit overrides, and report enabled or skipped coverage. Installed OpenCode startup checks remain opt-in and use an isolated profile without a model prompt. The scripts still run the Python suite twice; Rust's own suite remains separate.

The actual Windows command completed both passes successfully with the three local Rust artifacts enabled. Each pass ran 419 tests with three skips: the unavailable directory-symlink case and the two opt-in installed-OpenCode tests. Git Bash syntax checking passed for the Unix script; the Unix runtime itself was not exercised here.
