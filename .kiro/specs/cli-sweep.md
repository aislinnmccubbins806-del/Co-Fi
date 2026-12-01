# CLI sweep specification

## Requirements

- Scan is read-only for the selected workspace.
- Inspect only root `TODO.md` and `TASKS.md` (128 KB maximum each) and bounded Git status/history metadata.
- Never expose file paths or commit messages from Git output in evidence.
- Store generated records outside the project in a per-user application data directory keyed by the canonical path.
- Continue with a clear signal when Git is unavailable or the workspace is not a repository.
- Emit UTF-8 JSON and stable documented exit behavior.

## Acceptance

The fixture sweep reports checklist counts and bounded evidence, leaves the workspace tree unchanged, and can be exported as the declared project-state shape.

