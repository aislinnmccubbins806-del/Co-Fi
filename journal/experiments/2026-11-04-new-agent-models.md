# Model discovery during agent creation

`/new agent PROVIDER` and `/agent new PROVIDER [NAME]` now queue one automatic model-list request after startup reaches ready, unless an explicit `--model` was supplied. Discovery uses the existing asynchronous provider adapter and selected transport, including the Rust service path; no new Python transport or catalog was added. No prompt is sent. Available names and IDs appear in the owning session with `/model MODEL_ID` guidance and existing source labels. Missing catalogs show an explicit error and retry/default guidance. Pending discovery is tied to the session object so closing or replacing a session cannot redirect it to another agent.

Validation uses local tests for deferred discovery, one request only, no prompt, model selection routing, explicit-model bypass, and stale-session removal, plus the terminal regression suite. Authenticated OpenCode model access was not tested by this change.
