# Caffie refresh excludes disconnected registrations

Code review found that `available()` excluded disconnected/error sessions while discovering new helpers but included previously registered tools for those sessions in its final grant list. After revoking a helper and losing its connection, `/caffie tools` could therefore grant it again despite its failed state. The final filter now excludes both states while retaining identity checks.

Regression coverage exercises real Rust registration/grant/revocation with a DeckCraft-typed helper and an API-parent fixture: initial registration, revoke, disconnected/error state, explicit refresh with no grant and empty RPC listing, recovery, and a new explicit refresh restoring the grant. No model prompt is sent. Five Caffie tests passed in 3.208 seconds; all eight agent-tool integration tests passed in 6.556 seconds, covering delegation, revocation, replacement and cancellation paths.

This does not revoke pre-existing authority automatically, cancel in-flight work, or claim authenticated model delegation. The manual now distinguishes refresh, revocation and recovered helpers. Existing release wheels predate this source fix.
