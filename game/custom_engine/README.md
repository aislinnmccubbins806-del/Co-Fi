# Cof-Ai custom desktop engine

This is the canonical local game runtime. It uses only Python's standard-library Tkinter canvas: no browser, Godot, network service, or game-engine install is required.

Its original player sheet is stored at `game/cof-ai-player-select-v1.png` so the bundled Tk PNG reader can load it reliably.

All five routes now use layered scenic backgrounds, hand-detailed code-drawn platforms, lantern gates, water, glow particles, and richer collectible effects. Routes span 2,050 world units and use seven or eight platforms each; visuals never own collision geometry.

Run from the repository root:

```powershell
python -m game.custom_engine.main
```

Use `1`, `2`, or `3` to select a traveler, Enter to start, A/D or arrow keys to move, and Space/W/Up to jump. Each landing grants one ground jump plus one mid-air double jump. The game saves the selected traveler, current route, and coin total under `%APPDATA%\CofAi\custom-engine-save.json`.

From character select, press `A` for the Agent Deck. Use `1` or `2` to select Codex or Kiro, write an optional opening prompt, and press Enter. Cof-Ai opens only the selected CLI in a separate terminal rooted at the folder Cof-Ai was launched from; switch providers from the deck whenever you like.

On Windows, **Open Cof-Ai Hub** requests a separate unified hub for the same workspace. It does not send the direct-launch prompt field or start a provider; select agents and send messages inside the hub.

Press `D` at character select for Workbench: choose a project folder, then press `S` to initialize, sweep it, and receive one evidence-linked quest. Press `A` to accept that quest or `C` to record it as complete. The workbench runs the same local `companion` CLI and shows its summary, signals, evidence, and quest in the desktop app.
