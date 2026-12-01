# Guided setup and delegated submission audit

One read-only reviewer found two concrete command-path defects. `/image` could bypass guided model selection and omit reviewed initial context; helper dispatch could be reported as rejected when logging failed after `manager.send` had returned. No paid services were involved.

Fixed image submission gating for the guided session through connecting/model/configuring/work stages. Setup state and reviewed context are preserved after rejection; explicit setup cancellation permits ordinary image submission. Four image tests and five guided setup tests passed. The tmux image verifier now tries an image command before model selection and requires rejection without a provider prompt.

Separated helper dispatch from post-dispatch local bookkeeping. Logging/display failure now reports that the task was submitted, keeps ownership while it runs, and permits its eventual bounded response to arrive. Failure to initialize response state prevents stale text from being delivered as a result. A Rust-policy-backed test injects a logging error after dispatch, checks the helper remains reserved, then observes one real fixture response with no resend. Seven agent-tool integration tests passed.

The first broad integration-enabled run executed 589 tests with five skips and one failure: an overflow assertion read session status outside its lock, during the manager's status/request/event transition. The test now waits under the session lock rather than interpreting an intermediate state as completed. All 52 manager tests passed afterward. This fixes the assertion's synchronization; it does not claim a newly fixed production permission vulnerability.

The subsequent integration-enabled suite passed: 591 tests, five skipped, with local Rust command/provider/pixel-art backends and installed Craft checks enabled. The run preceded one additional analogous setup fix: helper dispatch now rejects a target still in guided setup, regardless of selected recipient. All eight helper integration tests passed after that change, including a no-dispatch check that preserves the target's reviewed context and leaves no reservation. The broad suite has not been repeated after that final localized change.

Real tmux `--images` verification exited 0: image input before model selection was rejected without any prompt; after guided setup it delivered exact PNG bytes, rejected a missing image, recovered from closing during setup and removed its temporary project after normal exit. No authenticated model calls or paid services were used.
