# Provider registry validation

Provider registration previously read an unbounded JSON file and silently let a later duplicate name override an earlier entry. The registry now has a 128,000-byte read and write bound, a 100-entry limit, strict integer version validation, case-insensitive duplicate-name rejection, and a symbolic-link check. Loading, saving and removal validate the registry before acting, and an invalid file is left untouched. Explicit registrations can still intentionally override auto-discovery.

Tests cover invalid UTF-8, duplicate names, oversized files, entry and serialized-size limits, preservation on failure, symbolic-link check behavior and concurrent registrations. The current local provider list loaded successfully. The link check does not provide an atomic filesystem security boundary.

The full Python regression subsequently ran 418 tests with no failures and one skipped directory-symlink test, with both Rust backends, isolated OpenCode startup and pixel art enabled.
