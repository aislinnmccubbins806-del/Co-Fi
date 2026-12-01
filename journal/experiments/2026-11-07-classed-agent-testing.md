# Role/class agent workflow testing

Exercised custom role creation and field editing through the Rust role backend and installed Codex through Rust transport. Verified all customized fields reached the selected provider only after `/role apply`, while another agent received nothing and both command policies remained `ask` despite an `automatic` recommendation.

New fault injection reproduced a duplicate-submission risk: `_log_message` or `_record_task` throwing after manager submission caused `/role apply` to return failure and retain the staged role. The fix commits the submitted-role record and clears its draft immediately after local submission, before display/log bookkeeping. Later local errors now report that submission occurred and outcome is unconfirmed. A failure before manager submission still preserves the draft. No automatic resend occurs.

Extended the installed-provider verifier to edit a class while an old snapshot is staged, confirm that snapshot remains unchanged, discard it, close the agent and restore with `--role`. Restore stages the updated class without prompting; explicit apply delivers the updated content with permissions still unchanged.

Validation: installed-provider role verifier passed using local simulated model replies. Eleven role tests, 103 terminal tests and five guided-setup tests passed (119 total). No paid model request or Claude test was performed. Model adherence to the role remains unverified. The analogous post-submission handling concern for ordinary chat/shared-context paths remains outside this role-specific fix.
