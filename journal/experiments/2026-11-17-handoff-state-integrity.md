# Verification handoff state integrity

Reviewed failure paths after adding request discovery. Found that status selected the last marker by precedence even when markers contradicted each other, and could display completed without requiring a passing report. Also found that the host silently scanned only an initial queue slice, potentially overlooking later pending work forever.

Rust status now rejects state records without a claim, conflicting terminal states, denied-plus-started states, completion/failure without a started marker, and completion without a matching passing startup report. Invalid evidence remains visible in `/verify list`. These are consistency checks, not authentication of writable local files.

The host's bounded scan now fails explicitly above 1000 directory entries before selecting any request. It no longer silently ignores the tail of an overfull queue. There is no automatic archive, deletion or replay. The manual explains stopping hosts and archiving reviewed terminal requests while preserving unknown/active claims.

Eight focused Rust tests passed. The first parallel run exposed a test-fixture directory collision because timestamps alone can repeat at Windows clock resolution; added an atomic counter to test-directory names, then all tests passed. This test fix did not change request approval or production validation.

Rebuilt the release verification-host executable offline with one build job. Real tmux handoff checks passed for queued/no-execution, explicit denial, fake-probe approval, matching report and request inventory. The test uses no real provider or model account. The existing real Kiro request was not executed or replaced.
