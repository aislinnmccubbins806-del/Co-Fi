# Agent option validation

Fixed an ordering problem in `/agent new`, `/New Agent`, and `/resume`: standalone flags were removed before the values of `--model` and `--role` were checked. A malformed command such as `/agent new kiro --role --terminal scout` could therefore treat `scout` as the role and enable terminal callbacks. Options requiring values are now checked in their original order, and missing or empty values reject the command before a session is started or a role is staged.

The hub terminal suite passed 80 tests. The role suite passed seven tests with one Rust-backend-dependent test skipped in this focused run. Regression tests cover terminal, terminal-input and workspace-trust flags following a missing value; valid option ordering continues to be covered by the existing tests.

Subsequently, `scripts\test-all.cmd` ran the full 430-test Python suite twice with no failures. Both runs used the available Rust command, provider-service and pixel-art executables; each skipped the unavailable directory-symlink test and two installed OpenCode tests, which were not configured for this run. The intermittent Windows workspace cleanup issue did not recur but remains unexplained.
