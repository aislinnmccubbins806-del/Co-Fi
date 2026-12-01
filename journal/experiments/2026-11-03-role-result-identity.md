# Role result identity

The hub now verifies that a role returned by the backend has the exact name requested before displaying or staging it, or using it to start or resume an agent. A mismatched response produces an error; it cannot start a session or cause instructions to be sent.

The role test suite passed with the real Windows Rust backend enabled. A deliberately mismatched fixture checked both agent startup and preparation, and the terminal-resume integration test also passed. This check does not replace the user's review of the role contents before applying them.
