# Claude permission cancellation and reused IDs

Claude's permission gate previously removed a pending request by ID when a cancellation arrived. If the ID had been reused after an earlier decision, a late cancellation could remove the newer request. The gate now tracks retired IDs with bounded hashes and counts; if an active request and an unresolved retired request share the ID, the session fails closed. A cancellation for only a retired request is consumed without clearing UI state. Reuse after that cancellation is observed remains supported.

Local tests cover old and new cancellations, multiple retired generations, capacity exhaustion and manager cleanup. The Claude gate and session suites passed with local fixtures; no authenticated Claude service was used.
