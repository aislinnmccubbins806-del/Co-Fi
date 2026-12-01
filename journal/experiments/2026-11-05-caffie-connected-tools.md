# Caffie connected-tool access

Implemented guided Caffie attachment to registered tools and live native helpers, plus `/caffie tools` for explicit refresh on the selected ready session. Python supplies presentation and provider definitions; all execution, grants, budgets and native action review use the existing Rust services. No new Python execution backend was introduced.

The guide accompanies each user message, reflects current grants and live identities, and records separate tool context in the session log. Native helper schemas are discovered through `@list`/`@describe`; Blender references the installed declarative schema. No other transcripts or account tokens are included. Setup preview lists connected helpers. Refresh explicitly regrants current tools; ordinary messages do not undo revocation.

Local tests exercise actual Rust registration/grants/revocation with an API adapter fixture and actual ACP subprocess startup receiving scoped MCP configuration before any prompt. Session name reuse does not inherit the guide. No authenticated model calls, paid tests, live uploads or native creative operations were made for this change. Codex/other non-ACP CLI MCP configuration remains manual; installed-provider tool discovery is not yet live-verified.

Also isolated two existing setup/role tests from the user's saved Caffie provider, which otherwise made tests depend on local preferences. The full Python run exercised 549 tests (25 skipped) and identified the second preference-dependent assertion; after fixing that test, the affected 9 role tests and both new Caffie integration tests passed. Earlier Caffie preference tests passed as well. The new integration tests also check that the actual outbound message carries the schema-discovery guide.
