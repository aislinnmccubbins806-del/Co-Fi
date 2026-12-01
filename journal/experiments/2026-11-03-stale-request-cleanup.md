# Stale request cleanup

A session event overflow already invalidated approvals, but the UI could retain references to the old request and staged answers until another request arrived or the session closed. The hub now removes handles and staged answers whose exact request is no longer pending during its next UI update, while preserving live requests in other sessions. It does not erase content the user explicitly displayed in scrollback.

Manager tests verified a pending approval is invalidated on a large-event overflow and cannot be answered, while another agent continues. Terminal tests verified stale UI references and staged answers are removed without affecting another session. All 16 ACP terminal integration tests passed with the Windows Rust backend.
