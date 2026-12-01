# One failed provider close no longer strands other sessions

Inspection found that SessionManager.close stopped at the first close_session exception, leaving later sessions unattempted. It now attempts all session closes, retains the first exception, and raises it after the loop. No failed close is retried; a failed provider may still need external cleanup, and the error is not suppressed. Coordinator cleanup continues to use the existing finally block to close its own adapter.

Validation: three targeted regression tests passed, including a real local subprocess behind a deliberately failing close, with ResourceWarning treated as an error. The subprocess exited and its temporary workspace was removed. Another 52 manager tests and eight coordinator tests passed. Tests also cover multiple failures, original-exception preservation, and no duplicate close on a subsequent manager shutdown.

This fixes a demonstrated independent lifecycle defect. It does not establish the cause of the older intermittent Windows directory lock. No authenticated provider, network call, or model prompt was used.
