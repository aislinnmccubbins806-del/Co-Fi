# Ambiguous Codex request resolution

Codex resolution notifications carry a request ID but no generation. After an answered or otherwise retired request, the same ID could be reused for a new approval before a late resolution arrived. The adapter and manager previously cleared the new approval as if the resolution necessarily described it.

The adapter now tracks counts of unresolved retired IDs using bounded hashes. A resolution that could refer to either an older retired request or a current request fails the affected session closed; a resolution observed before reuse allows normal reuse. Unsupported requests are also tracked, and an unsupported request cannot reuse an outstanding approval ID. If the tracking limit is reached, active resolutions are treated as ambiguous rather than guessed. This is a compatibility tradeoff for long-lived sessions and providers that reuse IDs without resolving prior requests.

Adapter tests reproduce the original race, cover normal resolved reuse, unsupported requests and capacity, and a manager test verifies the affected session stops without answering the newer request. Installed Codex permission cancellation passed through the experimental Rust bridge with a local model simulator; authenticated behavior remains unverified.

Follow-up coverage checks multiple retired generations with the same ID: one resolution only accounts for one generation, and a remaining ambiguous resolution fails closed. Installed Codex also restored history, cancelled a simulated slow turn and completed a later turn through the Rust bridge. A full regression with both Rust backends and isolated OpenCode startup ran 398 tests with no failures and one skipped directory-symlink test; the additional generation-count test passed separately.
