# Continue completed agent sessions

The existing named resume command required manual saving and had no bare-command guidance. `/resume` now lists open and saved sessions. `/resume NAME` selects an open live session without duplicating it or sending a prompt; otherwise the existing provider resume-ID path restores the saved conversation. Disconnected entries give explicit close-then-resume guidance; startup flags do not silently mutate an open session.

Completed provider turns remember only the existing workspace-scoped provider reference. This does not enable plaintext logs, replay prompts, persist tool grants or replace another conversation. Automatic persistence attempts once per provider identity; failures remain visible and can be retried explicitly. Forgetting a saved live identity prevents automatic recreation. API/native helpers and unconfirmed Claude IDs are excluded.

Verification: focused fixtures cover completion-event saving, restoration through a fresh hub, list/select without a model call, name-conflict protection, forgetting and unsupported adapters. Existing terminal tests also run. No live authenticated or paid provider call was used; real restoration still depends on the provider retaining its history.
