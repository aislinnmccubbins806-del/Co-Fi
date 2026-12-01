# Role template preview

Added `/role template NAME` so a user can read a starter role's mission, behavior, boundaries, instructions and advisory permission mode before creating a workspace copy. The preview does not create a role, send a message or change permissions. Added tester and architect starters alongside the existing templates.

The role tests passed, including read-only preview and creation of both new templates through the Windows Rust backend. Role instruction delivery continues to require a separate reviewed action; role recommendations do not grant permissions.
