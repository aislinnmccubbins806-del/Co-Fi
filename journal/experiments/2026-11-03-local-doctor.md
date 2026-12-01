# Local setup diagnostics

Added `/doctor` to the hub. It shows the selected workspace and provider transport, whether the Rust command backend file exists, detected provider file status, and an observed Windows profile lookup failure for automatically detected Kiro. File detection does not establish startup, login, compatibility or model access; the command starts no provider and sends no prompt.

The provider-home suite passed 12 tests and the hub terminal suite passed 82. In a real Windows pseudo-terminal the command showed the local provider files and the environment's profile lookup error, and the hub exited cleanly without starting a provider. A separate no-prompt Kiro probe in this restricted environment failed during initialization with `home directory not found`; the user's earlier normal-profile Kiro session is a separate observation.

Follow-up: `/doctor` also reports missing configured provider-home directories and unreadable home settings while retaining its other checks. The provider-home suite passed 13 tests and the hub terminal suite passed 82. No local tmux executable or cached package was found in the project or Git installation; no tmux session was tested.

The check now also reports invalid provider configuration without mistaking it for an empty provider list, and checks for the selected Rust provider-service file. It still does not start the service or verify it is functional. The provider-home suite passed 14 tests and the hub terminal suite passed 82.
