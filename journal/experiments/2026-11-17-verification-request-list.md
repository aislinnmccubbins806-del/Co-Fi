# Discoverable verification requests

The user resumed implementation. Inspected the existing real Kiro request `28992-1794444533184251200`: still pending, with no claim or executed report. No duplicate request or provider run was created.

Added `/verify list` so users can find request IDs and states without preserving long IDs from earlier screens. Rust performs the read-only inventory. It scans at most 1000 directory entries, returns at most 50 requests and labels partial results. Valid entries show their check and recorded state; malformed/unreadable evidence appears as invalid rather than being treated as pending or hiding the other requests. An absent queue returns empty without creating directories. Listing cannot claim, approve, execute or retry a request.

Updated CLI help, Caffie guidance, CLI reference and provider-verification manual. The normal-profile host still requires a separate user launch and per-request explicit review. This remains a source-checkout feature; no new packaged-wheel claim is made.

Checks passed:

- Six Rust verification-handoff tests, including read-only empty listing, invalid evidence and partial listing.
- Six frontend tests and five Caffie guidance tests.
- Rebuilt the release verification-host executable with locked offline dependencies and one Cargo build job.
- Real tmux `--rust-provider --verification-handoff`: pending inventory, denied request without probe execution, approved fake-probe report, final denied/completed inventory, guided setup, shutdown and temporary-project cleanup. No real provider/account used by this test.
- Invoked the rebuilt Rust list operation against the actual checkout: it returned only the existing pending Kiro request, with `truncated:false`.

This adds a practical discovery command; it does not claim the normal-profile startup check or remaining account/CapCut work is complete.
