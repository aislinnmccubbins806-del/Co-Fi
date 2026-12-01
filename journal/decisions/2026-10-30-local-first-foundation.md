# Local-first foundation

Date: 2026-10-30

## Goal

Set up the project as a local desktop companion, as clarified by the user.

## What changed

- Created the Python CLI package organized into command, context, adapter, output, planning, storage, and sweep subpackages, plus shared JSON contracts.
- Added bounded task-file and Git metadata scanning, deterministic quest planning, explicit quest transitions, JSON export, provider path discovery, and manual-only handoff output.
- Added a native Godot project shell and a small placeholder meadow level.
- Copied all six concept-art references into `docs/assets/`.
- Added project docs, Kiro steering/specs/hooks/workflow, and fixture-based tests.

## Why this approach was chosen

Keep the core local and avoid writing into the scanned workspace. Use the Python CLI as the project/quest authority; keep game progress in Godot's local save. A broad scan or automatic coding-agent CLI invocation would expose more project content and increase side effects without being required for the first slice.

## Kiro involvement

Created project steering and implementation evidence files from the updated handoff specification. The workflow recipe is read-only and opt-in. Hook definitions use Kiro's standalone JSON hook format.

## What failed

Godot editor validation is unavailable in this environment because the Godot executable is not installed/on `PATH`.

## What was learned

The supplied spec called for the first task to establish structure, CLI, schemas, game shell, and fixture verification. The Godot game currently uses placeholder geometry; art slicing and polished animation remain later work.

## Checks run and results

- CLI fixture suite: passed twice after final implementation updates (5 tests per pass), including a disposable Git repository.
- Installed CLI command (`companion --help`, provider inventory, init/sweep/next-quest/export): passed two end-to-end fixture passes; the fixture remained unchanged.
- JSON Schema documents and Kiro hook/workflow JSON: parsed and validated successfully.
- Python CLI package/tests: compile check passed.
- Godot runtime/editor validation: not run; Godot was not found in this environment.

## Next decision

Open Godot 4 to validate the game project in the editor, then continue CLI adapter and vertical-slice work.

