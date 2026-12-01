# Rust audit test regression

The offline Rust suite initially failed because a test selected audit events using only `proposal_id` and an `input_` action prefix. Command IDs and input IDs are separate namespaces and can have the same number, so that filter also selected the command's `input_enabled` event. The test now independently verifies that command event and selects input events using their owning `command_id`; it continues to check approval, single-use delivery and redaction. No production permission or audit behavior changed.

The full `cargo test --locked --offline` run then passed across the library and integration test binaries, including actual Windows child-process, input, transport and pixel-art fixtures. This does not verify authenticated providers or a tmux session.

Follow-up: checked the user-facing `/agent audit` with the real Rust command backend and a local ACP fixture. The first command and input both had ID 1; the audit labeled the pipe-enabling event as a command and the input-delivery event with both input and owning command IDs. The input contents remained absent. All 17 ACP terminal integration tests passed; installed-provider behavior remains unverified. The user guide now explains that the counters can overlap.
