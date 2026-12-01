# Full CLI regression

Ran the Python test suite with the real Windows Rust command backend and experimental Rust provider service configured: 353 tests ran, four skipped, with no failures. Ran the full offline Rust suite; its first run exposed two service tests still asserting protocol version 2 after the Claude bridge moved the service to version 3. Updated those assertions and reran the full Rust suite successfully.

Ran the optional Python tests for two installed OpenCode sessions in isolated profiles, the optional Rust transport startup check using installed OpenCode, and the Rust pixel-art adapter test. All passed. OpenCode received no model prompt in these checks. The Rust optional startup test is a no-op unless its environment variable is set, so it was explicitly enabled for the separate run. These results do not verify authenticated provider behavior or tmux, which remain open.
