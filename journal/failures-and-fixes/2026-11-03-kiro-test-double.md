# Kiro transport test double

The broader Python regression initially failed 23 Kiro tests at setup: the mock provider factory lacked the newer `transport` and `rust_service` keyword arguments. The test double now accepts and records them, and a test confirms that an explicit Rust selection reaches the factory. This is a test-fixture repair, not a change to Kiro provider behavior.

The complete suite was rerun with both Rust backends, the pixel renderer and isolated installed-OpenCode startup enabled: 382 tests ran with no failures and one directory-symlink test skipped. A separate interactive Windows pseudo-terminal opened a fixture session, inspected `/art status`, and ran a harmless user command to an observed zero exit. This was not a tmux or authenticated-provider test.
