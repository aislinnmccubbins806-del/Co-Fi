# Explicit saved-session replacement

Saving a new provider session under a name already used by a different saved session previously replaced the old resume pointer silently. `/save-session` now preserves that entry and explains `/save-session --replace`; saving the same provider ID again remains allowed. The comparison and write occur under the existing workspace lock, including across processes. Replacement changes only Cof-Ai's pointer and does not delete provider-owned history.

Store and hub tests cover conflicts, same-session saves, explicit replacement and simultaneous writers; provider authentication and restoration remain separate verification work.
