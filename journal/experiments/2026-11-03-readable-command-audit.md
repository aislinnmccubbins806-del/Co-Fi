# Readable command audit

The selected session's command audit now renders labeled events instead of raw JSON. It identifies the session, origin, backend command or input ID, mode at the time and observed exit code when available. Pipe acceptance is labeled as distinct from child consumption; unknown event types remain visibly unrecognized. The latest 200 events are retained in memory only. Backend IDs are distinct from provider request review handles.

Terminal tests and the Windows Rust backend and user-command tests passed. A real `/run` test checked the displayed authorization and exit while ensuring its command arguments did not appear in the audit. These checks do not establish installed-provider callback compatibility or persistent auditing.
