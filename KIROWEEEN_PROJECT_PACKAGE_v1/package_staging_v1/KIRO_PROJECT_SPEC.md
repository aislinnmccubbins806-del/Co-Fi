# Cof-Ai: Developer Companion Platform
## Agent Handoff Specification

**Status:** Initial implementation specification  
**Target:** Cof-Ai local vertical slice  
**Primary experience:** A developer runs a project sweep, receives one manageable quest, completes it, and sees their companion and level respond.

## 1. Product summary

Cof-Ai is a local desktop developer companion that turns mental overload into a small, actionable recovery loop. A small pixel game made with a free local game engine is the user interface and reward experience; the Python CLI is the read-only project-scanning and quest-planning backend.

The product combines:

- A pixel-art companion pet.
- A developer avatar.
- A floating agentic workflow companion.
- A project-state sweep.
- Task decomposition into one clear next quest.
- A small platformer-style level.
- Persistent progress and companion reactions.

The game is not a general-purpose autonomous coding agent. The first release must demonstrate one polished vertical slice:

```text
Overwhelmed developer
        ↓
Project sweep
        ↓
Readable project-state summary
        ↓
One recommended quest
        ↓
Quest completion or blocked state
        ↓
Level progress and companion response
```

## 2. Product goals

### Must achieve

1. Make the user's current work feel less overwhelming.
2. Reduce a project state into one achievable next action.
3. Make progress emotionally and visually legible.
4. Preserve enough context that the user does not have to reconstruct their work state.
5. Demonstrate meaningful Kiro-assisted development through `.kiro`, specs, steering, hooks, testing, and documented decisions.

### Must not become

- A complete IDE.
- A full Mario-style game.
- An unrestricted multi-agent swarm.
- An autonomous system that edits user code without explicit approval.
- A backend-heavy platform before the core loop works.

## 3. Characters and visual identity

### Companion pet

A small teal fox-like digital creature with amber eyes and a glowing chest patch. It represents continuity, encouragement, and the visible emotional state of the user's project.

### Developer avatar

A tired but determined hoodie-wearing developer with headphones, a notebook, and a small tool belt. The avatar represents the human doing the work.

### Agent companion

A floating robot/firefly-like helper with a single glowing eye, segmented shell, small wings, and orbiting task fragments. It represents the workflow wrapper and project sweep.

### Visual rules

- Use crisp 16-bit/32-bit pixel art.
- Use the established deep-indigo, teal, cream, amber, moss, cyan, and coral palette.
- Keep fantasy and technology visibly integrated.
- Use original silhouettes and motifs.
- Do not copy Mario, Sonic, or any other commercial game's characters, tiles, logos, or exact visual language.

## 4. Repository structure

```text
project-root/
├── README.md
├── LICENSE
├── CONTRIBUTING.md
├── .gitignore
├── .env.example
│
├── .kiro/
│   ├── specs/
│   ├── steering/
│   ├── hooks/
│   └── workflows/
│
├── docs/
│   ├── idea/
│   │   ├── concept.md
│   │   ├── problem-and-audience.md
│   │   ├── core-loop.md
│   │   ├── character-design.md
│   │   ├── world-and-level-design.md
│   │   └── feature-roadmap.md
│   ├── architecture/
│   │   ├── system-overview.md
│   │   ├── data-model.md
│   │   ├── event-flow.md
│   │   ├── state-management.md
│   │   └── security-and-privacy.md
│   ├── manual/
│   │   ├── getting-started.md
│   │   ├── user-guide.md
│   │   ├── developer-guide.md
│   │   ├── configuration.md
│   │   ├── troubleshooting.md
│   │   └── cli-reference.md
│   └── assets/
│       ├── character-sheets/
│       ├── palette/
│       ├── backgrounds/
│       └── level-assets/
│
├── journal/
│   ├── README.md
│   ├── decisions/
│   ├── experiments/
│   ├── failures-and-fixes/
│   └── milestone-summaries/
│
├── game/
│   ├── README.md
│   ├── godot/
│   │   ├── project.godot
│   │   ├── scenes/
│   │   ├── scripts/
│   │   ├── assets/
│   │   └── tests/
│   ├── rust/
│   │   ├── Cargo.toml
│   │   └── src/
│   ├── cpp/
│   │   ├── CMakeLists.txt
│   │   ├── include/
│   │   ├── src/
│   │   └── tests/
│   └── java/
│       ├── build.gradle
│       └── src/
│
├── agent-cli/
│   ├── README.md
│   ├── pyproject.toml
│   ├── src/companion_cli/
│   │   ├── main.py
│   │   ├── commands/
│   │   ├── sweep/
│   │   ├── planning/
│   │   ├── context/
│   │   ├── adapters/
│   │   ├── storage/
│   │   └── output/
│   ├── config/
│   └── tests/
│
├── shared/
│   ├── schemas/
│   │   ├── project-state.schema.json
│   │   ├── task.schema.json
│   │   ├── quest.schema.json
│   │   └── companion.schema.json
│   ├── protocol/
│   └── fixtures/
│
├── scripts/
│   ├── setup.sh
│   ├── dev.sh
│   ├── test-all.sh
│   └── build-release.sh
│
└── tests/
    ├── integration/
    ├── end-to-end/
    └── fixtures/
```

## 5. Language boundaries

| Area | Required technology | Responsibility |
|---|---|---|
| Local game and desktop UI | Custom Python/Tkinter engine | Native game loop, UI, rendering, input, animation, demo flow |
| Agent workflow CLI | Python | Project sweep, context collection, task analysis, quest generation |
| Shared contracts | JSON Schema | Stable data formats between CLI and game |
| Optional high-performance core | Rust | Future native modules |
| Optional native runtime | C++ | Future game/runtime integration or performance experiments |
| Optional Android/JVM path | Java | Future mobile adapter, not required for the first slice |

Python and its standard-library Tkinter runtime are first-release requirements. Rust, C++, and Java remain optional extension points rather than mandatory dependencies. The local game engine is intentionally custom and small; keep game logic small and avoid adding a browser frontend, local web server, or third-party game-engine dependency.

## 6. Core system architecture

```text
User project
    ↓
Python agent-cli
    ├── filesystem adapter
    ├── git adapter
    ├── task/context parser
    └── quest planner
    ↓
project-state.json / quest.json
    ↓
Local game bridge (custom engine launches the CLI and exchanges JSON)
    ↓
Game state manager
    ├── companion state
    ├── level state
    ├── reward state
    └── session state
    ↓
Pixel game and UI
```

The CLI may inspect root-level `TODO.md` and `TASKS.md` (bounded to 128 KB each) and read-only Git status/history metadata. It must not modify source files in the first release. Store CLI records in a per-user application data folder keyed by canonical workspace path. The custom desktop app runs locally, invokes the installed CLI as a child process using argument arrays, and consumes its JSON output/export. No browser, hosted service, network connection, or third-party game engine is required for the core flow. Keep the CLI as the authority for project and quest state; keep game-only progress in a versioned local JSON save. Provider discovery may check executable paths, but no Claude, Codex, OpenCode, Kiro, or other coding-agent CLI may be invoked automatically. Any handoff must be shown for user review and copied manually.

## 7. First-release user flow

1. User launches the local desktop game.
2. The app introduces the pet, developer avatar, and agent companion.
3. User selects or enters a project workspace.
4. User starts a project sweep.
5. The game invokes the CLI, which gathers safe, read-only evidence.
6. The app displays a plain-language project-state summary.
7. The system proposes one quest with a clear completion condition.
8. User accepts, edits, or skips the quest.
9. User completes the quest externally or marks it complete in the demo flow.
10. The companion reacts and the level unlocks a new section.
11. The user can view the saved state and resume later. Project/quest state comes from the CLI; game progress is saved locally by the game.

## 8. Initial CLI commands

```text
companion init
companion sweep
companion status
companion next-quest
companion accept <quest-id>
companion edit <quest-id> --title "..." --completion-criterion "..."
companion complete <quest-id>
companion block <quest-id> --reason "..."
companion skip <quest-id>
companion export --format json
companion providers
companion handoff --provider codex
companion history
```

### Command requirements

`init` creates per-user local configuration and confirms the workspace.  
`sweep` performs a read-only project scan.  
`status` prints the latest normalized state.  
`next-quest` creates or retrieves one recommended quest.  
`complete` records an explicit completion event.  
`block` records a blocker without treating it as failure.  
`export` produces JSON consumable by the local Godot game.
`accept`, `edit`, and `skip` update explicit quest states or user-approved quest text. `history` lists completed/skipped events. `providers` checks paths only; `handoff` prints context for manual review and copy/paste and sends nothing.

## 9. Shared data contracts

### Project state

```json
{
  "projectId": "string",
  "workspacePath": "string",
  "scannedAt": "ISO-8601 timestamp",
  "summary": "plain-language summary",
  "signals": {
    "unfinishedTasks": 0,
    "blockedTasks": 0,
    "recentChanges": 0,
    "uncommittedChanges": 0,
    "contextSwitchSignals": 0
  },
  "evidence": [],
  "recommendedQuestId": "string|null"
}
```

### Quest

```json
{
  "id": "quest-001",
  "title": "string",
  "description": "string",
  "reason": "string",
  "completionCriteria": ["string"],
  "estimatedEffort": "small|medium",
  "status": "proposed|accepted|completed|blocked|skipped",
  "sourceEvidence": ["string"],
  "createdAt": "ISO-8601 timestamp",
  "completedAt": "ISO-8601 timestamp|null"
}
```

### Game state

```json
{
  "companionMood": "calm|tired|curious|encouraged|celebrating",
  "companionEnergy": 0,
  "levelId": "meadow-01",
  "unlockedSections": ["start"],
  "coins": 0,
  "completedQuests": [],
  "lastQuestId": null,
  "updatedAt": "ISO-8601 timestamp"
}
```

## 10. Game systems

The first game slice requires:

- Basic left/right movement.
- Jumping.
- Collision with platforms.
- Water or hazard reset behavior.
- Collectible coins.
- A finish point or quest gate.
- Companion idle, concern, encouragement, and celebration states.
- One short level using the established terrain assets.
- A visible transition after quest completion.

The game does not require combat, procedural generation, multiplayer, inventory, or a complete world map.

## 11. Persistence and safety

- Store game progress in a versioned JSON file in the operating system's per-user application data directory. Keep project and quest records in the CLI's local storage.
- Never store API keys in source control.
- Provide `.env.example`, never a populated `.env`.
- Make CLI scans read-only by default.
- Show the user what evidence was used to create a quest.
- Allow the user to reject, edit, skip, or block a quest.
- Treat blocked work as useful state, not as a user failure.

## 12. Documentation requirements

### Idea documentation

Explain the problem, audience, emotional hook, core loop, characters, levels, and why the game layer exists.

### Journal documentation

Every meaningful development session should record:

```text
Date:
Goal:
What changed:
Why this approach was chosen:
Kiro involvement:
What failed:
What was learned:
Next decision:
```

### Final manual

The manual must explain installation, configuration, CLI commands, launching the local Godot app, project scanning, quest states, game controls, troubleshooting, and extension points.

## 13. Kiro implementation evidence

The project must use Kiro meaningfully and preserve that evidence in the repository.

Create and maintain:

- Specs for the core loop, CLI sweep, quest planner, and game bridge.
- Steering files for architecture, coding standards, safety, and visual consistency.
- Hooks for tests, schema validation, documentation updates, and journal reminders.
- Workflows for setup, test, build, and demo preparation.
- Journal entries describing important Kiro-assisted decisions.

Do not create decorative `.kiro` files that are disconnected from implementation.

## 14. Development phases

### Phase 1: Repository foundation

- Create the directory structure.
- Add README, license, environment template, and contribution rules.
- Add initial `.kiro` specs and steering files.
- Add journal template.

### Phase 2: CLI foundation

- Implement `init`, `sweep`, `status`, and `export`.
- Add safe filesystem and Git adapters.
- Define and validate JSON schemas.
- Add fixtures and unit tests.

### Phase 3: Quest planning

- Normalize project signals.
- Generate one quest at a time.
- Add explicit acceptance, completion, block, and skip states.
- Expose evidence used for recommendations.

### Phase 4: Local game foundation

- Build a small Godot desktop game shell and onboarding UI.
- Add movement, jumping, collision, water reset, platforms, and coins.
- Import the established pixel-art assets.
- Add companion reactions.

### Phase 5: Local integration

- Connect the Godot game to the local CLI process and exported JSON.
- Add quest gates and completion rewards.
- Persist and reload game state.
- Test the full vertical slice.

### Implemented campaign extension

The local game currently provides five short, original platforming routes: Mosslight Crossing, Observatory Steps, Crystal Relay, Lantern Canopy, and Horizon Bridge. The player can select Teal fox, Developer, or Firefly bot before entering. Every route uses the same reviewed movement constants, coins, hazards, lantern gate, companion response, and local save state. This is deliberately a small, original platforming loop rather than a copy of a commercial game's levels or art.

### Phase 6: Polish and submission

- Improve onboarding and error states.
- Add a short demo mode for judges.
- Complete the manual and journal.
- Verify public repository requirements.
- Record the demo video.

## 15. Definition of done for the first vertical slice

The first slice is complete when a fresh user can:

1. Start the app without unexplained setup failures.
2. Run a project sweep.
3. Understand the resulting summary.
4. See one recommended quest and why it was selected.
5. Accept or edit the quest.
6. Complete or block the quest.
7. See the companion respond.
8. Enter or unlock a short playable level.
9. Collect coins and reach the level goal.
10. Reload the app and retain the relevant state.

## 16. Agent starting instructions

Begin by creating the repository structure and documentation skeleton. Do not begin with visual polish or a broad feature set.

The first implementation task should be:

```text
Create the project tree, initialize the Python agent-cli package, create the shared JSON schemas, add the initial Godot desktop game shell, and write tests proving that a fixture project can be scanned and exported as valid project-state JSON.
```

Before adding new features, the agent must:

- Read this specification.
- Read the relevant `.kiro` steering files.
- Add or update a Kiro spec for the feature.
- Add a journal entry when a meaningful architectural decision is made.
- Keep sweeps read-only with respect to project files; store generated companion state in per-user application data.
- Keep the first demo path working after every milestone.

The guiding principle is:

> Build one emotionally clear, technically honest loop before expanding the world.

