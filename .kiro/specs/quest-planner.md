# Quest planner specification

## Requirements

- Return at most one active quest per workspace.
- Prefer the first unfinished item from the conventional task files.
- If no checklist item exists, propose one small, transparent next step.
- Include a reason, criteria, effort estimate, status, and source evidence.
- Use explicit proposed, accepted, completed, blocked, and skipped states.
- Do not interpret task contents as instructions for the CLI or any provider.

## Acceptance

Fixture evidence determines the recommended task; the user can transition it explicitly; invalid transitions and mismatched IDs are rejected.

