# YouTube channel workflow

User requested channel reads, upload preparation and publishing after explicit approval. They do not yet have a Google Cloud Desktop OAuth client, so setup instructions are included in `/youtube setup` and the manual. No live account action was attempted.

Added `cofai-youtube-service.exe`: Windows WinHTTP, SHA256/BCrypt randomness, Google desktop OAuth with loopback state + PKCE, refresh handling, DPAPI account storage, private resumable upload, upload status/explicit resume, owned-video reads and separately reviewed public publication. Rust owns frozen requests, one-shot decisions, transport, upload records and account credentials. Python only orchestrates terminal setup and review. Existing agent-tool grants can expose the helper without exposing account-control methods to models.

Publication verifies channel ownership and a processed private video, snapshots metadata, rechecks the revision, sends If-Match and preserves mutable status fields. Writes are never automatically retried. Upload source files are workspace-contained and held against modification during review/transfer. Persisted recovery records block duplicate uploads of the same content. Unknown publication outcomes are not silently resubmitted.

Local tests initially exposed that DPAPI cannot operate in this restricted Windows profile. Production remains fail-closed, including an encryption canary before starting OAuth. Tests use a clearly labeled injected fixture store (never compiled into the service's production selection), not plaintext production credentials. `/youtube doctor` and `scripts/verify-youtube-local.py` let the normal user verify their actual profile. Observed offline report: `.tools/youtube-local-jpk2zzwv/report.json`: random/hash/preparation/approval checks pass; actual credential encryption false. Live connection remains unverified.

Ten Rust protocol tests passed, with one normal-profile DPAPI test explicitly ignored. Coverage includes real loopback callback parsing/PKCE exchange against a fake token/API peer, private upload, denied/replayed grant rejection, revision/ownership checks, frozen source file and explicit transfer resume. Native hub integration passed real Rust service startup, helper registration/delegation, keyboard review and local preparation without any network requests or credential creation.

References checked against current official Google docs: desktop OAuth, YouTube resumable uploads, videos.insert, videos.update and channels.list. The current upload docs no longer support relying on the old unverified-project private-only policy; Cof-Ai explicitly sends private visibility regardless.

Remaining verification: Windows encryption in the normal user profile, actual Google client/consent, read-only channel identity, approved private test upload/processing and separately approved publication. No live channel, paid model or existing user project was used for testing.

Full regression: Rust suite passed (normal-profile DPAPI test explicitly ignored); CLI discovery completed 543 tests with 24 environment/opt-in skips. Independent direct Windows DPAPI invocation also failed with Win32 error 2 in this restricted profile; the doctor now records the error code. Real local preparation remained successful and no network was used. Added a distinct known-HTTP-rejection state so a rejected request can be corrected and reviewed anew, while uncertain outcomes remain blocked from blind replay.

