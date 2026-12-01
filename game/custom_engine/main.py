"""Cof-Ai's intentionally small, native desktop platformer runtime.

Run from the repository root with: python -m game.custom_engine.main
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .levels import LEVELS, THEMES, WORLD_WIDTH, Level, Rect
from .physics import PLAYER_HEIGHT, PLAYER_WIDTH, Player, step, touches_gate

WIDTH, HEIGHT = 1100, 680
CHARACTERS = ("Teal fox", "Developer", "Firefly bot")
BACKGROUND_FILES = {
    "meadow": "meadow.png",
    "observatory": "observatory.png",
    "cavern": "cavern.png",
    "canopy": "canopy-v1.png",
    "horizon": "horizon-v1.png",
}
PLATFORM_PALETTES = {
    "meadow": ("#22384a", "#6ea85a", "#b9e66a", "#42775b"),
    "observatory": ("#31364c", "#84869b", "#d6b36b", "#57607b"),
    "cavern": ("#1d3950", "#377b89", "#7ee2de", "#295568"),
    "canopy": ("#203d47", "#467c5c", "#9fd66b", "#2c6759"),
    "horizon": ("#394056", "#637e6c", "#e1b96f", "#855b68"),
}


def _source_root() -> Path | None:
    package = Path(__file__).resolve().parent
    candidate = package.parents[1]
    return candidate if candidate / 'game/custom_engine' == package else None


def _asset_path(name: str) -> Path:
    root = _source_root()
    if root is not None:
        return root / 'game' / ('cof-ai-player-select-v1.png' if name == 'cof-ai-player-select-v1.png' else 'art/backgrounds/' + name)
    return Path(__file__).resolve().parent / 'assets' / name


def _companion_environment():
    environment = os.environ.copy()
    root = _source_root()
    if root is not None:
        source = str(root / 'agent-cli/src')
        inherited = environment.get('PYTHONPATH')
        environment['PYTHONPATH'] = source + (os.pathsep + inherited if inherited else '')
    return environment


def _tk_asset_path(name: str) -> str:
    path = _asset_path(name)
    # Tk on Windows handles relative resource paths consistently in this
    # OneDrive checkout. Resolve from the module, not from an assumed cwd.
    try:
        return Path(os.path.relpath(path)).as_posix()
    except ValueError:  # Different Windows drives have no relative path.
        return path.as_posix()


class CofAiGame:
    def __init__(self, workspace: Path | None = None) -> None:
        global tk
        import tkinter as tk
        self.root = tk.Tk()
        self.root.title("Cof-Ai - local companion")
        self.root.resizable(False, False)
        self.canvas = tk.Canvas(self.root, width=WIDTH, height=HEIGHT, highlightthickness=0, bg="#101827")
        self.canvas.pack()
        self.keys: set[str] = set()
        self.screen = "select"
        self.workspace = (workspace or Path.cwd()).resolve()
        self.provider = "codex"
        self.provider_paths = {"codex": shutil.which("codex"), "kiro": shutil.which("kiro-cli")}
        self.agent_status = "Choose a provider or open the Cof-Ai Hub."
        self.cli_state: dict[str, object] | None = None
        self.cli_quest: dict[str, object] | None = None
        self.workbench_status = "Choose a folder, then press S to initialize, sweep, and receive one quest."
        self.launch_was_down = False
        self.command_entry = tk.Entry(self.root, font=("Segoe UI", 12), bg="#102238", fg="#f0f6ff", insertbackground="#f0f6ff", relief="flat")
        self.command_entry.bind("<Return>", self._launch_from_entry)
        self.hub_button = tk.Button(self.root, text="Open Cof-Ai Hub", command=self._launch_hub,
                                    font=("Segoe UI", 11, "bold"), bg="#27455b", fg="#ffffff")
        self.workspace_entry = tk.Entry(self.root, font=("Segoe UI", 11), bg="#102238", fg="#f0f6ff", insertbackground="#f0f6ff", relief="flat")
        self.workspace_entry.insert(0, str(self.workspace))
        self.character = 0
        self.level_index = 0
        self.total_coins = 0
        self._load_save()
        self.level: Level = LEVELS[0]
        self.player = Player.at_spawn(self.level)
        self.coins: set[int] = set()
        self.clear_ready = False
        self.jump_was_down = False
        self.camera_x = 0.0
        self.last_time = time.perf_counter()
        self.frames = self._load_frames()
        self.backgrounds = self._load_backgrounds()
        self._bind_inputs()
        self.draw()
        self.root.after(16, self.tick)

    @staticmethod
    def _save_path() -> Path:
        app_data = Path(os.environ.get("APPDATA", Path.home())) / "CofAi"
        app_data.mkdir(parents=True, exist_ok=True)
        return app_data / "custom-engine-save.json"

    def _save(self) -> None:
        self._save_path().write_text(json.dumps({"character": self.character, "level": self.level_index, "coins": self.total_coins}), encoding="utf-8")

    def _load_save(self) -> None:
        """Load only validated game-owned values; malformed saves are ignored."""
        try:
            saved = json.loads(self._save_path().read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if not isinstance(saved, dict):
            return
        for key, upper in (("character", len(CHARACTERS) - 1), ("level", len(LEVELS) - 1)):
            value = saved.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                if key == "character":
                    self.character = max(0, min(value, upper))
                else:
                    self.level_index = max(0, min(value, upper))
        coins = saved.get("coins")
        if isinstance(coins, int) and not isinstance(coins, bool):
            self.total_coins = max(0, coins)

    def _load_frames(self) -> list[list[tk.PhotoImage]]:
        sheet_path = _tk_asset_path('cof-ai-player-select-v1.png')
        sheet = tk.PhotoImage(file=str(sheet_path))
        frames: list[list[tk.PhotoImage]] = []
        for row in range(3):
            character_frames: list[tk.PhotoImage] = []
            for column in range(4):
                crop = tk.PhotoImage()
                self.root.tk.call(str(crop), "copy", str(sheet), "-from", column * 362, row * 362, (column + 1) * 362, (row + 1) * 362)
                character_frames.append(crop.subsample(5, 5))
            frames.append(character_frames)
        self._sheet = sheet  # Retain source image for Tk.
        return frames

    def _load_backgrounds(self) -> dict[str, tk.PhotoImage]:
        """Load local concept backgrounds once and retain them for Tk."""
        return {
            theme: tk.PhotoImage(file=_tk_asset_path(filename))
            for theme, filename in BACKGROUND_FILES.items()
        }

    def _bind_inputs(self) -> None:
        self.root.bind("<KeyPress>", self._on_key_press)
        self.root.bind("<KeyRelease>", self._on_key_release)
        self.root.protocol("WM_DELETE_WINDOW", self.root.destroy)

    def _on_key_press(self, event: tk.Event) -> None:
        if event.widget not in (self.command_entry, self.workspace_entry, self.hub_button):
            self.keys.add(event.keysym.lower())

    def _on_key_release(self, event: tk.Event) -> None:
        if event.widget not in (self.command_entry, self.workspace_entry, self.hub_button):
            self.keys.discard(event.keysym.lower())

    def _launch_from_entry(self, _event: tk.Event) -> str:
        self._launch_provider()
        return "break"

    def _pressed(self, *names: str) -> bool:
        return any(name in self.keys for name in names)

    def _start(self) -> None:
        self.screen = "play"
        self.level = LEVELS[self.level_index]
        self.player = Player.at_spawn(self.level)
        self.coins.clear()
        self.clear_ready = False
        self.jump_was_down = self._pressed("space", "w", "up")
        self._save()

    def tick(self) -> None:
        now = time.perf_counter()
        dt = min(now - self.last_time, 1.0 / 30.0)
        self.last_time = now
        if self.screen == "select":
            if self._pressed("1", "2", "3"):
                self.character = int(next(key for key in ("1", "2", "3") if key in self.keys)) - 1
            if self._pressed("return", "space"):
                self._start()
            elif self._pressed("a"):
                self.screen = "agent"
                self.keys.discard("a")
            elif self._pressed("d"):
                self.screen = "workbench"
                self.keys.discard("d")
        elif self.screen == "play":
            if self._pressed("escape"):
                self.screen = "select"
            elif self.clear_ready and self._pressed("n", "return"):
                if self.level_index == len(LEVELS) - 1:
                    self.screen = "select"
                    self.level_index = 0
                else:
                    self.level_index += 1
                    self._start()
            elif not self.clear_ready:
                direction = int(self._pressed("d", "right")) - int(self._pressed("a", "left"))
                jump_is_down = self._pressed("space", "w", "up")
                # Jump only on the key edge. Holding Space must not make the
                # player re-jump immediately after a landing.
                jump_pressed = jump_is_down and not self.jump_was_down
                step(self.player, self.level, direction, jump_pressed, dt)
                self.jump_was_down = jump_is_down
                for index, coin in enumerate(self.level.coins):
                    if index not in self.coins and abs(self.player.x - coin[0]) < 28 and abs(self.player.y - coin[1]) < 38:
                        self.coins.add(index)
                        self.total_coins += 1
                if touches_gate(self.player, self.level):
                    self.clear_ready = True
                    self._save()
        elif self.screen == "agent":
            if self._pressed("escape"):
                self.screen = "select"
                self.keys.discard("escape")
            if self._pressed("1"):
                self.provider = "codex"
            elif self._pressed("2"):
                self.provider = "kiro"
            launch_is_down = self._pressed("return")
            if launch_is_down and not self.launch_was_down:
                self._launch_provider()
            self.launch_was_down = launch_is_down
        elif self.screen == "workbench":
            if self._pressed("escape"):
                self.screen = "select"
                self.keys.discard("escape")
            elif self._pressed("s"):
                self.keys.discard("s")
                self._initialize_and_sweep()
            elif self._pressed("a"):
                self.keys.discard("a")
                self._transition_quest("accept")
            elif self._pressed("c"):
                self.keys.discard("c")
                self._transition_quest("complete")
            elif self._pressed("m"):
                self.keys.discard("m")
                self.screen = "agent"
        self.draw()
        self.root.after(16, self.tick)

    def draw(self) -> None:
        self.canvas.delete("all")
        if self.screen != "agent":
            self.command_entry.place_forget()
            self.hub_button.place_forget()
        if self.screen != "workbench":
            self.workspace_entry.place_forget()
        if self.screen == "select":
            self._draw_select()
        elif self.screen == "agent":
            self._draw_agent_deck()
        elif self.screen == "workbench":
            self._draw_workbench()
        else:
            self._draw_level()

    def _draw_select(self) -> None:
        self.canvas.create_text(WIDTH / 2, 110, text="COF-AI", fill="#f5d78e", font=("Consolas", 42, "bold"))
        self.canvas.create_text(WIDTH / 2, 165, text="A tiny local platformer - no browser, no external engine.", fill="#d9e7ef", font=("Segoe UI", 15))
        self.canvas.create_text(WIDTH / 2, 220, text="Choose your traveler", fill="#ffffff", font=("Segoe UI", 22, "bold"))
        for index, name in enumerate(CHARACTERS):
            x = 220 + index * 330
            selected = index == self.character
            self.canvas.create_rectangle(x - 110, 270, x + 110, 500, fill="#284259" if selected else "#1b2a3c", outline="#f5d78e" if selected else "#526d86", width=4 if selected else 2)
            self.canvas.create_image(x, 365, image=self.frames[index][0])
            self.canvas.create_text(x, 455, text=f"{index + 1}. {name}", fill="#ffffff", font=("Segoe UI", 15, "bold"))
        self.canvas.create_text(WIDTH / 2, 570, text="1 / 2 / 3 selects   |   Enter or Space begins", fill="#b9cddd", font=("Segoe UI", 16))
        self.canvas.create_text(WIDTH / 2, 615, text="A/D or arrows move   |   Space/W/Up jumps   |   D opens Workbench   |   A opens Agent Deck", fill="#94adc0", font=("Segoe UI", 13))

    def _draw_agent_deck(self) -> None:
        self.canvas.configure(bg="#101827")
        self.canvas.create_rectangle(0, 0, WIDTH, HEIGHT, fill="#101827", outline="")
        self.canvas.create_text(WIDTH / 2, 72, text="COF-AI AGENT DECK", fill="#f5d78e", font=("Consolas", 30, "bold"))
        self.canvas.create_text(WIDTH / 2, 112, text=f"Workspace: {self.workspace}", fill="#a9c5d9", font=("Segoe UI", 11))
        self.canvas.create_text(WIDTH / 2, 154, text="Select who you want to work with", fill="#ffffff", font=("Segoe UI", 18, "bold"))
        providers = (("codex", "1. Codex", "Interactive Codex terminal"), ("kiro", "2. Kiro", "Interactive Kiro terminal"))
        for index, (key, label, detail) in enumerate(providers):
            x = 305 + index * 490
            selected = key == self.provider
            available = self.provider_paths[key] is not None
            fill = "#27455b" if selected else "#17283a"
            outline = "#f5d78e" if selected else "#4d7089"
            self.canvas.create_rectangle(x - 190, 205, x + 190, 335, fill=fill, outline=outline, width=4 if selected else 2)
            self.canvas.create_text(x, 245, text=label, fill="#ffffff" if available else "#8293a0", font=("Segoe UI", 20, "bold"))
            status = detail if available else "Not found on PATH"
            self.canvas.create_text(x, 285, text=status, fill="#b8d4df" if available else "#b97575", font=("Segoe UI", 11))
        self.canvas.create_text(WIDTH / 2, 380, text="For direct launch: optional opening prompt (sent as one argument):", fill="#d8e7ef", font=("Segoe UI", 13))
        self.command_entry.place(x=190, y=405, width=720, height=38)
        self.hub_button.place(x=430, y=451, width=240, height=36)
        self.canvas.create_text(WIDTH / 2, 512, text="1 / 2 selects a CLI   |   Enter launches the selected CLI directly", fill="#ffffff", font=("Segoe UI", 15, "bold"))
        self.canvas.create_text(WIDTH / 2, 545, text="The Cof-Ai Hub opens without sending the prompt above.", fill="#a9c5d9", font=("Segoe UI", 12))
        self.canvas.create_text(WIDTH / 2, 580, text=self.agent_status, fill="#f5d78e", font=("Segoe UI", 12, "bold"))
        self.canvas.create_text(WIDTH / 2, 630, text="Esc returns to character select", fill="#94adc0", font=("Segoe UI", 12))

    def _draw_workbench(self) -> None:
        self.canvas.configure(bg="#101827")
        self.canvas.create_rectangle(0, 0, WIDTH, HEIGHT, fill="#101827", outline="")
        self.canvas.create_text(WIDTH / 2, 54, text="COF-AI WORKBENCH", fill="#f5d78e", font=("Consolas", 28, "bold"))
        self.canvas.create_text(92, 104, anchor="w", text="Project folder", fill="#d8e7ef", font=("Segoe UI", 12, "bold"))
        self.workspace_entry.place(x=92, y=122, width=916, height=34)
        self.canvas.create_text(WIDTH / 2, 184, text="S: initialize + sweep + next quest    A: accept quest    C: complete quest    M: Agent Deck", fill="#b9d1df", font=("Segoe UI", 12))
        self.canvas.create_rectangle(62, 210, 1038, 596, fill="#14243a", outline="#4d7089", width=2)
        if self.cli_state is None:
            body = self.workbench_status
        else:
            summary = str(self.cli_state.get("summary", "No summary returned."))
            signals = self.cli_state.get("signals", {})
            evidence = self.cli_state.get("evidence", [])
            quest_title = str(self.cli_quest.get("title", "No quest yet.")) if self.cli_quest else "No quest yet."
            quest_reason = str(self.cli_quest.get("reason", "")) if self.cli_quest else ""
            quest_status = str(self.cli_quest.get("status", "")) if self.cli_quest else ""
            evidence_lines = "\n".join(f"- {item}" for item in list(evidence)[:4]) or "- No evidence"
            body = (
                f"PROJECT SUMMARY\n{summary}\n\n"
                f"SIGNALS\n{signals}\n\n"
                f"RECOMMENDED QUEST ({quest_status})\n{quest_title}\n{quest_reason}\n\n"
                f"EVIDENCE\n{evidence_lines}"
            )
        self.canvas.create_text(88, 232, anchor="nw", width=920, text=body, fill="#edf6fa", font=("Consolas", 12), justify="left")
        self.canvas.create_text(WIDTH / 2, 622, text=self.workbench_status, fill="#f5d78e", font=("Segoe UI", 11, "bold"))
        self.canvas.create_text(WIDTH / 2, 654, text="Esc returns to character select. Sweeps read only TODO.md, TASKS.md, and bounded Git metadata.", fill="#94adc0", font=("Segoe UI", 11))

    def _launch_provider(self) -> None:
        executable = self.provider_paths.get(self.provider)
        if executable is None:
            self.agent_status = f"{self.provider.title()} is not available on PATH."
            return
        prompt = self.command_entry.get().strip()
        arguments = [executable]
        if self.provider == "kiro":
            arguments.append("chat")
        if prompt:
            arguments.append(prompt[:4000])
        try:
            subprocess.Popen(
                arguments,
                cwd=str(self.workspace),
                creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
            )
            self.agent_status = f"Opened {self.provider.title()} in a separate terminal for this workspace."
        except OSError as error:
            self.agent_status = f"Could not launch {self.provider.title()}: {error}"

    def _launch_hub(self) -> None:
        """Open the unified hub only after the user explicitly selects it."""
        if os.name != "nt":
            self.agent_status = "The Cof-Ai Hub currently requires a Windows terminal."
            return
        if not self.workspace.is_dir():
            self.agent_status = "The project folder is not accessible. Choose an existing folder."
            return
        environment = _companion_environment()
        try:
            subprocess.Popen(
                [sys.executable, "-m", "companion_cli.hub.terminal", "--workspace", str(self.workspace)],
                cwd=str(_source_root() or Path(__file__).resolve().parent), env=environment,
                creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
            )
            self.agent_status = "Cof-Ai Hub launch requested; no prompt was sent."
        except OSError as error:
            self.agent_status = f"Could not open Cof-Ai Hub: {error}"

    def _companion_arguments(self, command: str, *extra: str) -> list[str]:
        """Build the only allowed local-CLI invocation shape: no shell text."""
        return [sys.executable, "-m", "companion_cli.main", command, *extra, "--workspace", str(self.workspace)]

    def _run_companion(self, command: str, *extra: str) -> dict[str, object]:
        arguments = self._companion_arguments(command, *extra)
        # The source path is data for the environment rather than an argument
        # to the companion parser. It keeps the launcher usable before package
        # installation while preserving the same local CLI implementation.
        environment = _companion_environment()
        try:
            result = subprocess.run(
                arguments,
                cwd=str(_source_root() or Path(__file__).resolve().parent),
                env=environment,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise RuntimeError(f"Companion could not run: {error}") from error
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "Companion did not return a result.")
        try:
            parsed = json.loads(result.stdout)
        except json.JSONDecodeError as error:
            raise RuntimeError("Companion returned invalid JSON.") from error
        if not isinstance(parsed, dict):
            raise RuntimeError("Companion returned an invalid result object.")
        return parsed

    def _set_workbench_workspace(self) -> bool:
        candidate = Path(self.workspace_entry.get().strip()).expanduser()
        if not candidate.is_dir():
            self.workbench_status = "That project folder is not accessible. Choose an existing folder."
            return False
        self.workspace = candidate.resolve()
        self.workspace_entry.delete(0, "end")
        self.workspace_entry.insert(0, str(self.workspace))
        return True

    def _initialize_and_sweep(self) -> None:
        if not self._set_workbench_workspace():
            return
        # Once a fresh sweep is requested, an older quest must not remain
        # actionable under a new workspace or alongside partially refreshed data.
        self.cli_state = None
        self.cli_quest = None
        try:
            self._run_companion("init")
            state = self._run_companion("sweep")
            quest = self._run_companion("next-quest")
            self.cli_state, self.cli_quest = state, quest
            self.workbench_status = "Sweep complete. Cof-Ai read local signals and proposed one small quest."
        except RuntimeError as error:
            self.workbench_status = f"Workbench error: {str(error)[:220]}"

    def _transition_quest(self, action: str) -> None:
        if not self.cli_quest or not isinstance(self.cli_quest.get("id"), str):
            self.workbench_status = "Run a sweep first so Cof-Ai has a quest to update."
            return
        try:
            self.cli_quest = self._run_companion(action, str(self.cli_quest["id"]))
            past_tense = {"accept": "accepted", "complete": "completed"}[action]
            self.workbench_status = f"Quest {past_tense}. Use S for a refreshed recommendation when ready."
        except RuntimeError as error:
            self.workbench_status = f"Workbench error: {str(error)[:220]}"

    def _draw_level(self) -> None:
        sky, terrain, accent = THEMES[self.level.theme]
        self.canvas.configure(bg=sky)
        self.camera_x = max(0.0, min(self.player.x - WIDTH * 0.40, WORLD_WIDTH - WIDTH))
        offset = self.camera_x
        background = self.backgrounds[self.level.theme]
        # The scene scrolls slowly behind the level, creating depth without
        # changing collision coordinates or obscuring the playable route.
        background_x = background.width() / 2 - offset * 0.20
        self.canvas.create_image(background_x, background.height() / 2, image=background)
        self._draw_atmosphere(self.level.theme)
        self.canvas.create_rectangle(0, 638, WIDTH, HEIGHT, fill="#15394e", outline="")
        self.canvas.create_line(0, 638, WIDTH, 638, fill="#8bd9dc", width=3)
        self.canvas.create_text(18, 18, anchor="nw", text=f"{self.level_index + 1}/5  {self.level.name}", fill="#ffffff", font=("Segoe UI", 15, "bold"))
        self.canvas.create_text(WIDTH - 18, 18, anchor="ne", text=f"Coins {len(self.coins)}/{len(self.level.coins)}  |  Total {self.total_coins}", fill="#f5d78e", font=("Segoe UI", 14))
        for platform in self.level.platforms:
            self._draw_platform(platform, offset, self.level.theme)
        gate_x, gate_y = self.level.gate
        self._draw_gate(gate_x - offset, gate_y)
        for index, (coin_x, coin_y) in enumerate(self.level.coins):
            if index not in self.coins:
                self._draw_coin(coin_x - offset, coin_y)
        frame = 3 if not self.player.on_ground else (2 if self.player.vx > 1 else 1 if self.player.vx < -1 else 0)
        self.canvas.create_image(self.player.x + PLAYER_WIDTH / 2 - offset, self.player.y + PLAYER_HEIGHT / 2, image=self.frames[self.character][frame])
        self.canvas.create_text(self.player.x + PLAYER_WIDTH / 2 - offset, self.player.y - 18, text="Cof-Ai", fill="#dcf7ff", font=("Segoe UI", 9, "bold"))
        if self.clear_ready:
            label = "Campaign complete! Press N or Enter" if self.level_index == len(LEVELS) - 1 else "Lantern reached! Press N or Enter"
            self.canvas.create_rectangle(260, 270, 840, 370, fill="#17233a", outline="#f5d78e", width=3)
            self.canvas.create_text(WIDTH / 2, 320, text=label, fill="#ffffff", font=("Segoe UI", 20, "bold"))

    def _draw_atmosphere(self, theme: str) -> None:
        """Small foreground accents preserve readability over rich backdrops."""
        colors = {"meadow": "#b9f6d0", "observatory": "#f5d48e", "cavern": "#7ee2de", "canopy": "#8cead0", "horizon": "#ffc978"}
        color = colors[theme]
        for index in range(10):
            x = 45 + index * 119
            y = 88 + (index * 47) % 240
            self.canvas.create_oval(x, y, x + 3, y + 3, fill=color, outline="")

    def _draw_platform(self, platform: Rect, offset: float, theme: str) -> None:
        rock, grass, highlight, detail = PLATFORM_PALETTES[theme]
        left = platform.x - offset
        right = left + platform.width
        top = platform.y
        bottom = platform.y + platform.height
        self.canvas.create_rectangle(left, top, right, bottom, fill=rock, outline="#102238", width=2)
        self.canvas.create_rectangle(left, top, right, min(top + 9, bottom), fill=grass, outline=highlight, width=1)
        for x in range(int(left) + 12, int(right), 26):
            self.canvas.create_line(x, top + 13, x - 6, min(bottom - 5, top + 29), fill=detail, width=2)
        # Vines and tiny growth turn each rectangle into a hand-built ledge.
        if theme in {"meadow", "canopy", "horizon"}:
            for x in range(int(left) + 18, int(right), 52):
                length = 10 + int(abs(x)) % 21
                self.canvas.create_line(x, top + 8, x + 2, min(bottom - 2, top + length), fill="#5bb27a", width=2)
        if theme == "cavern":
            for x in range(int(left) + 20, int(right), 58):
                self.canvas.create_polygon(x, top + 10, x + 5, top + 19, x - 4, top + 22, fill="#75e7e1", outline="")
        if theme == "observatory":
            for x in range(int(left) + 15, int(right), 62):
                self.canvas.create_oval(x, top + 12, x + 6, top + 18, fill="#d6b36b", outline="")

    def _draw_gate(self, gate_x: float, gate_y: float) -> None:
        self.canvas.create_rectangle(gate_x - 28, gate_y - 72, gate_x - 15, gate_y + 72, fill="#26364c", outline="#f5d78e", width=2)
        self.canvas.create_rectangle(gate_x + 15, gate_y - 72, gate_x + 28, gate_y + 72, fill="#26364c", outline="#f5d78e", width=2)
        self.canvas.create_arc(gate_x - 28, gate_y - 82, gate_x + 28, gate_y - 20, start=0, extent=180, style="arc", outline="#f5d78e", width=4)
        self.canvas.create_oval(gate_x - 12, gate_y - 102, gate_x + 12, gate_y - 78, fill="#fff0a0", outline="#ffbd58", width=2)
        self.canvas.create_line(gate_x - 42, gate_y + 58, gate_x + 42, gate_y + 58, fill="#6ee2dc", width=3)

    def _draw_coin(self, coin_x: float, coin_y: float) -> None:
        self.canvas.create_oval(coin_x - 13, coin_y - 13, coin_x + 13, coin_y + 13, fill="#ffd95a", outline="#fff4ac", width=1)
        self.canvas.create_oval(coin_x - 7, coin_y - 10, coin_x + 7, coin_y + 10, fill="#f3a93e", outline="#fff4ac", width=2)
        self.canvas.create_line(coin_x - 16, coin_y, coin_x - 21, coin_y, fill="#fff4ac", width=2)
        self.canvas.create_line(coin_x + 16, coin_y, coin_x + 21, coin_y, fill="#fff4ac", width=2)


def main() -> None:
    parser = argparse.ArgumentParser(description="Cof-Ai custom local game and project Workbench")
    parser.add_argument("--workspace", type=Path, default=Path.cwd(), help="Existing project directory (default: current directory)")
    parser.add_argument("--smoke-test", action="store_true", help="Load artwork and render test frames, then exit")
    args = parser.parse_args()
    try:
        workspace = args.workspace.expanduser().resolve(strict=True)
        if not workspace.is_dir():
            raise ValueError('not a directory')
    except (OSError, ValueError, RuntimeError):
        parser.error('workspace must be an accessible existing directory')
    try:
        game = CofAiGame(workspace)
    except ImportError as error:
        if error.name not in {'tkinter', '_tkinter'}:
            raise
        parser.exit(1, 'Cof-Ai game requires Python with Tk support. The terminal CLI can run separately.\n')
    if args.smoke_test:
        # This verifies Tk can load the real sprite sheet and render a frame
        # and every level backdrop without leaving an interactive window open.
        game.root.withdraw()
        game.root.update_idletasks()
        for index in range(len(LEVELS)):
            game.screen = "play"
            game.level_index = index
            game.level = LEVELS[index]
            game.player = Player.at_spawn(game.level)
            game.draw()
        game.screen = "workbench"
        game.draw()
        game.screen = "agent"
        game.draw()
        game.root.update_idletasks()
        game.root.destroy()
        return
    game.root.mainloop()


if __name__ == "__main__":
    main()
