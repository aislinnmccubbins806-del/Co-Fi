# Godot checks

`test_level_playability.py` models Cof-Ai's player jump constants and verifies every adjacent platform transition plus the gate position across all five levels. It is a deterministic agent playthrough of the intended route, useful before opening the project in Godot.

`test_campaign_integrity.py` checks active scene references, required campaign systems, and the 3-by-4 player-sprite atlas.

Run all campaign checks from the repository root:

```powershell
python -m unittest discover -s game/godot/tests -v
```

Open and run `project.godot` in Godot 4 for the final runtime/editor playtest. No Godot executable is currently available in this workspace.
