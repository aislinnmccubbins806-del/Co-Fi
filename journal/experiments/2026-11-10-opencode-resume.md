# Installed OpenCode startup and restoration

Cof-Ai discovery found the project-local native OpenCode executable at `.tools/opencode-home/.opencode/bin/opencode.exe`. Enabled COFAI_OPENCODE_TEST with this executable and ran test_opencode_installed.py: both concurrent and sequential startup tests passed.

Extended the sequential integration test to use the public `/agent select one`, `/save-session`, `/agent close one`, and `/resume one` commands. The old session was closed and removed. The replacement session reached ready and retained the same actual provider session ID. No hub task was sent and the session remained idle. Both tests passed again in 11.210 seconds.

The test uses disposable profiles and workspaces, no credentials and no model prompt. This verifies startup, session identity persistence and empty-session restoration against the installed provider; it does not establish authenticated model access, conversation-history replay, permissions, cancellation of active work or provider command callbacks. Cleanup completed without a temporary-directory error.
