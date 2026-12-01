# Explicit copying from the terminal

The user reported that their latest live check worked but they could not copy its output. Inspection found the native console input mode deliberately disables Quick Edit to receive mouse-wheel events; depending on the terminal host, this interferes with normal selection. Added `/copy` for the selected session's retained display (or local setup display without a session) and `/copy reply` for the current/latest assistant text. No automatic clipboard writes or model sends occur.

Windows clipboard writes use Unicode and a temporary invisible owner window, bounded to two million encoded bytes. The allocation is released on failure and transferred to Windows only after SetClipboardData succeeds. Clipboard contention is reported without an automatic retry. Text remains sanitized for display and may still contain private user content.

Validation: two focused command tests and all 103 terminal tests passed. They verify selected-session isolation, partial-response selection, no prompt submission, and honest empty/busy failure behavior. Actual clipboard transfer in the user's terminal remains to be checked; tests do not overwrite the user's clipboard. The user's generic success report is not enough to classify the live callback's exact protocol or permission outcome.
