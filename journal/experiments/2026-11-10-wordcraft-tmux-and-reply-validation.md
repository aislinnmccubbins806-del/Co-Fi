# WordCraft terminal workflow and malformed native reply handling

`python scripts/verify-tmux-startup.py --rust-provider --wordcraft --soundcraft` passed. Real terminal review exercised WordCraft creation, selection/replacement, denied DOCX save with no output, approved DOCX save with XML content verification, PDF export and helper close. SoundCraft import, denied/approved native save and non-silent WAV export also passed in the same hub. Guided Caffie fixture setup, setup cancellation, normal quit, session removal and temporary directory cleanup completed. No model accounts, audio playback or external services were used.

A bounded independent review found a concrete error-classification defect in the shared Craft wrapper. Native responses missing result, returning null/scalar results, or containing both result and error could be accepted or reported as rejected after an action had already been sent. Subsequent calls remained possible, and scalar results could reach Python's dictionary-only code.

Rust now validates the response envelope and tools/call result shape. Explicit well-formed RPC errors remain reported rejections. Malformed replies set the connection's failed flag, close the native transport and report outcome unknown; the consumed action is audited unknown and cannot be replayed. Tool content must be an array of typed objects, text blocks must contain text, isError must be boolean when present, and structuredContent must be an object when present.

Seven focused Rust tests passed, including invalid-envelope/result cases and a real local PowerShell JSON-RPC fixture returning null after a reviewed call. That test confirms failed state, consumed approval, unknown audit and refusal of replay or another stage. Eight real Craft hub integration tests passed after rebuilding the native service. This is failure-path and local app evidence, not authenticated parent-model or visual/listening verification.

The independent reviewer rechecked the fix and found no remaining defect in the reported path. That follow-up was code/test inspection; execution evidence is from the primary test runs recorded above.
