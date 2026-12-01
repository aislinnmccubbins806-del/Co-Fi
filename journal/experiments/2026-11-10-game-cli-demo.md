# Game and companion workflow regression

Ran the canonical custom-engine test suite, including its deterministic route controller, double-jump checks, character selection, save validation, real Tk initialization and CLI-backed Workbench flow. The initial eight-test run passed. This is the custom engine; legacy Godot/C++ directories were not treated as the current game.

Code inspection found a stale-state defect: `_initialize_and_sweep` committed a new workspace and updated pieces of its displayed state in sequence, leaving an older quest available if init/sweep/next-quest failed. A refresh now clears old state/quest after workspace validation and publishes both new values only after all steps return successfully. A regression injects failure at each of the three steps and verifies no old quest can be sent to the companion for completion.

Extended the real Workbench integration to accept and complete its fixture quest, then read `companion export` and require the matching quest ID/completed status. The selected fixture workspace still contains only its original TODO file; companion metadata remains in isolated app data. No provider command was run. Game-to-hub/provider launch tests inspect argument arrays with mocked process starts, so they are not evidence of actual child-window startup.

All nine custom-engine tests passed after the fix. Tk/assets initialized, all five deterministic routes passed, and the real local CLI workflow round-tripped. This does not establish a human visual/playability review or an authenticated agent completing the coding task.
