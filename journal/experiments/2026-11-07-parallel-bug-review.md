# Parallel bug review

At the user's request, three agents independently reviewed lifecycle/logging, tool routing/workflows, and Caffie setup. Reviewers supplied executable reproductions; the primary agent reviewed changes and added integration regressions.

Implemented findings:

- Deferred Caffie grants no longer undo explicit revocation. Missing helpers do not block the first task, and registrations replaced under the same name do not inherit deferred access. Pending bindings track the actual reviewed registration.
- Slash-leading first tasks/custom context preserve the original slash instead of receiving an extra slash from guided setup escaping.
- Text-marker workflows reject native JSON helpers before dispatch. Single native calls still preserve exact JSON and existing action review.
- Request-cleanup exceptions no longer skip coordinator/provider closure. The manager attempts all owned cleanup and preserves the first error.
- Conversation-writer worker allocation failure leaves no unusable worker reference or silently retained request. Explicit retries accept only new work.
- MCP bridge client-worker allocation failure closes the unowned socket, releases its admission slot and leaves the listener available for subsequent connections.

Focused tests cover exact revocation, helper closure/replacement, slash preservation, real Rust native dispatch, failed log workers, provider cleanup and actual loopback socket recovery. No live paid model calls were made; no sandbox permissions changed.

Combined validation: 571 Python tests ran successfully, with 25 skipped, using the actual Rust backend for opt-in integration coverage. The real tmux fixture check covered Caffie onboarding, API preset/configuration/preview, a bounded helper workflow, close-during-setup recovery and terminal exit.

Further review concerns retained for follow-up: unrelated exceptions during Hub-level pre-shutdown logging can still prevent later provider cleanup; errors after a provider accepts a prompt could be surfaced as local submission failure; workflow worker allocation failure may retain its synthetic caller grant. These are not claimed fixed by this batch.

November 10 follow-up: the first two concerns have dedicated fixes and regression tests in `test_hub_shutdown_failures.py` and `test_submission_boundaries.py`. The remaining workflow allocation leak was reproduced and fixed, including independent session cleanup after `run_end` fails. See [workflow cleanup verification](2026-11-10-workflow-allocation.md).
