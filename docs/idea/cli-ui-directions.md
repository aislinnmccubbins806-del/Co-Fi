# Cof-Ai terminal: five visual directions

These are **design drafts, not implemented screens**. They use the project's [palette and materials](../assets/palette/palette-and-materials.png), [observatory](../assets/backgrounds/background-observatory.png), [data cavern](../assets/backgrounds/background-data-cavern.png), and [meadow](../assets/backgrounds/background-meadow.png) references. The game suggests weathered dark stone, lantern-lit brass, little pools of cyan light, moss, paper, and pixel-sharp silhouettes. The mockups use ASCII so their structure is reviewable in any terminal; color descriptions explain what each area would look like.

All five keep one composer, an explicit selected recipient, per-session conversations, a readable approval state, and deliberate sharing. The current preview already has customizable local roles, user-submitted commands, and an opt-in Rust-backed command permission flow. The screens shown here are **proposals**, not views available today; provider capabilities and permissions differ. Illustrative approval choices assume the actual request offers them. None of the drafts assumes a provider has completed a task merely because it is quiet.

| Direction | First impression | Main interaction | Accent |
| --- | --- | --- | --- |
| Lantern Post | Cozy correspondence | Read and reply to a selected agent | Warm amber |
| Observatory Desk | Multi-agent control room | Scan a persistent session rail | Moon blue |
| Crystal Relay | Quiet technical transcript | Read long messages and code | Crystal cyan |
| Mosslight Trail | Meadow-inspired activity map | Triage the latest session events | Pale moss |
| Lantern Guild | Adventurer's character journal | Inspect roles and boundaries | Brass and parchment |

## Shared color foundation

These are proposed accessible **text colors**, adapted from the art rather than claims of exact pixel samples. Relative contrast ratios below are calculated against the proposed `#10182B` background; actual terminal themes, opacity, font rendering, and color quantization can change the result.

| Material | Foreground | Approx. contrast | Use |
| --- | --- | ---: | --- |
| Parchment cream | `#F3EAD3` | 14.75:1 | Main text, commands, response body |
| Lantern amber | `#FFC45D` | 11.20:1 | Selected session, focus and review attention |
| Crystal cyan | `#94E2D5` | 11.87:1 | Agent names, streaming, links |
| Soft coral | `#F38B75` | 7.38:1 | Errors and denied outcomes, accompanied by words |
| Pale moss | `#B7C7A0` | 9.84:1 | Completed labels and supporting details |
| Moon blue | `#AFC4F1` | 10.10:1 | Secondary headings and borders |

The dark navy is the intended canvas, not a requirement to override a developer's terminal background. A production implementation should test actual foreground/background pairs, offer a no-color mode, respect user color settings, and retain clear text when colors are unavailable. Text labels such as `READY`, `RUNNING`, `NEEDS REVIEW`, `DONE`, and `ERROR` carry meaning independently of color or symbols. The palette is not a promise that a provider supports any particular action.

---

## 1. Lantern Post — calm inbox

**Feeling:** the most direct descendant of the current hub. A little warm lantern marks the selected conversation; muted stone borders frame a large reading area. Best when the user is spending most of their time talking to one agent and occasionally checking the others.

```text
 COF-AI  /  project: Kiro_competition_shop                         [INBOX 2]
 ===========================================================================
       .--.       LANTERN POST
       |##|       A little light for each conversation.
       '--'
  [1] > Kiro / explorer     READY    [2]   Codex / engineer    RUNNING  *
 ---------------------------------------------------------------------------
  YOU
  Review the failing tests and tell me what you find.

  KIRO  /  explorer
  I found two failures in the command parser. I am checking their causes.

  [NEEDS REVIEW] Request @1: run the test suite
  /request @1 to inspect  |  respond with an offered choice
 ---------------------------------------------------------------------------
  TO: Kiro / explorer
  > _
  Left/Right switch  |  PgUp/PgDn scroll  |  /inbox  |  /help
```

**Color:** parchment text and moon-blue borders on indigo; amber for the selected session and review marker; cyan for the active agent; coral only alongside `ERROR` or `DENIED`. A small `*` denotes unread activity, not a color-only dot. The role name is an optional future field; omit it when none is selected.

**Behavior:** switching changes the recipient shown immediately above the composer. `/request @1` opens the real request for review; an offered choice must be explicitly sent. The inbox count is a proposal for unread activity, not a count of verified completed tasks.

**Tradeoff:** easiest to learn and least disruptive, but the other sessions remain mostly out of sight until selected or the inbox is opened.

## 2. Observatory Desk — two-pane control room

**Feeling:** the observatory's architectural arches and telescope instruments become a compact left rail and a bright reading desk. Best for supervising several agents at once.

```text
 COF-AI  /  OBSERVATORY                         workspace: Kiro_competition_shop
 +----------------------+------------------------------------------------------+
 | SESSIONS             | > KIRO / explorer                         [READY]    |
 | > Kiro     READY     |                                                      |
 |   Codex    RUNNING * | YOU  Find the cause of the failing test.             |
 |   Review   ERROR   ! |                                                      |
 |                      | KIRO  The parser rejects a valid quoted path.        |
 |       __/            |                                                      |
 |    __/ /             | [NEEDS REVIEW] @1  inspect the proposed command      |
 |   /___/              |                                                      |
 |     /\               |                                                      |
 | INBOX: 1 review      |                                                      |
 |        1 unread      |                                                      |
 +----------------------+------------------------------------------------------+
 | TO KIRO > _                                                                 |
 +-----------------------------------------------------------------------------+
 | Left/Right: session  |  /inbox  /requests  /help                           |
```

**Color:** moon-blue lines form the stone frame; the selected rail item is amber with a `>` marker; conversation body remains cream; cyan and moss distinguish speaker headings and observed completions. A request gets a clearly labeled amber header, not a decorative glow alone.

**Behavior:** the rail reports current state and unread indicators; it does not imply background work has completed. At widths below about 90 columns, collapse the rail into the single-line session header and keep the selected conversation and composer. The rail is display-only in this concept: existing Left/Right navigation still changes the target.

**Tradeoff:** strongest overview, but a fixed rail consumes reading width; the collapsed layout is essential for laptops and split terminals.

## 3. Crystal Relay — transcript first

**Feeling:** a quiet data cavern with a thin cyan seam for the conversation and tiny amber status marks. Almost the whole screen is available for streaming answers and code. Best for long technical responses.

```text
 COF-AI / CRYSTAL RELAY                         [2/3] > Codex  [RUNNING]
 workspace: Kiro_competition_shop                 Kiro: 1 unread  |  /inbox
 ---------------------------------------------------------------------------
     /\       *
    /<>\     CRYSTAL RELAY
    \  /     signals from your selected session
     \/
  YOU  10:42
  Explain why the parser rejects this path.

  CODEX  10:42  [streaming]
  The quoted argument reaches the parser with its backslashes intact.
  The failure happens later when the workspace is resolved...

  [OUTPUT CONTINUES]



 ---------------------------------------------------------------------------
  CODEX > _
  Left/Right session  |  PgUp/PgDn history  |  /requests  |  /help
```

**Color:** near-black indigo canvas; cream body; cyan speaker rule and selected agent; a small amber `RUNNING` marker; coral for explicit errors. Optional timestamps are neutral, locally displayed metadata and must not be invented for historical data lacking them. The `streaming` label appears only while output is arriving; it is not a guarantee of eventual success.

**Behavior:** minimize border chrome, keep text selectable and copyable, and distinguish replayed provider history with `[HISTORY]`. A review request inserts a full-width labeled block and stays visible in `/requests` even if the user switches sessions.

**Tradeoff:** most comfortable for code and long answers; users need the inbox for a full overview of other agents.

## 4. Mosslight Trail — task queue and activity

**Feeling:** the meadow's stepping stones and lantern checkpoints become a vertical activity trail. Best for users who think in tasks and want a quick history of which session needs attention.

```text
 COF-AI  /  MOSS LIGHT                                   project: Cof-Ai
 ---------------------------------------------------------------------------
  ACTIVITY TRAIL                                         /inbox  /requests
       /\_/\
      ( o.o )  .  *  .
       > ^ <   Follow the trail of your agents' work.

  > [READY]       Kiro / explorer
  |  Last task: inspect parser failure
  |  Result: response received; inspect before treating task as verified
  |
  + [RUNNING]     Codex / engineer
  |  Last task: investigate tests                     [1 unread]
  |
  + [NEEDS REVIEW] reviewer
     Request @1 is waiting for your decision
 ---------------------------------------------------------------------------
  SELECTED: Kiro / explorer   [READY]
  > _
  Left/Right select  |  /agent list  |  /help
```

**Color:** pale moss for trail rules and completed labels, warm amber for the selected stone, cyan for agent names, cream for actual task labels. The route never turns green merely because the agent answered: `DONE` refers to provider-reported turn completion, not verified task success.

**Behavior:** this is a conceptual inbox view; the conversation remains a separate scrollable view and switching sessions still selects the recipient. Selecting a row alone does not run a command, approve a request, or share context. A visible `NEEDS REVIEW` entry leads to the selected agent's actual request details.

**Tradeoff:** great for triage and audit visibility, but the trail takes space from long conversations and needs a straightforward way back to the transcript.

## 5. Lantern Guild — character-sheet orchestration

**Feeling:** the game companions' equipment, books, lanterns and little robot become a developer's field journal. Best for building and managing distinct agent characters and their boundaries.

```text
 COF-AI  /  LANTERN GUILD                                     project: Cof-Ai
 ---------------------------------------------------------------------------
      \ | /       THE GUILD REGISTER
     --(O)--      Roles, missions and boundaries
      / | \       _____________________________
  SELECTED AGENT     Kiro / "Moss"                         [READY]
  ROLE               Explorer       PROVIDER   Kiro
  MISSION            Investigate failures and report evidence.
  STYLE              Concise, curious, asks when requirements are unclear.
  BOUNDARIES         No automatic context sharing.
  COMMAND PERMISSION  Ask for each request.                 [VIEW POLICY]
 ---------------------------------------------------------------------------
  YOU    Check the failing test.
  MOSS   I found a likely parser issue. I have not changed files.
 ---------------------------------------------------------------------------
  TO MOSS > _
  Left/Right session  |  /requests  |  /inbox  |  /help
```

**Color:** amber heading and selection, cream role text, cyan provider/agent names, pale moss for boundaries, coral only for an actual denial or error. The character-sheet layout and `VIEW POLICY` control are future designs. The existing preview supports role editing and command policy through slash commands; this mockup does not represent a currently available panel.

**Behavior:** the role is a reusable starting point, while the displayed permissions belong to the particular agent and are independently editable. The user can inspect the exact role instructions before applying them. A role label never grants tools, auto-approves requests, or gives access to other conversations. Show actual effective permissions and distinguish them from unimplemented or provider-controlled capabilities.

**Tradeoff:** strongest fit for detailed agent systems and a memorable product identity; a character sheet must collapse when the user needs space for conversation or is working in a small terminal.

---

## 6. Crystal Trail — combined direction 3 + 4

**The idea:** Crystal Relay supplies the readable conversation; Mosslight Trail gives the interface a stronger sense of place. The little companion, lantern, stepping stones and vertical trail are visible parts of the design, not details reserved for an inbox. The transcript remains the main view; the fuller activity trail opens when requested.

**Main conversation — target 80×24:**

```text
     /\_/\       .  /\  .       COF-AI  /  CRYSTAL TRAIL
    ( o.o )       /<>\        project: Cof-Ai
     > ^ <        \  /        [1/2] > Kiro [RUNNING]   Codex [RUNNING] *
      .  *   .     \/         /inbox: activity   /requests: review
  ---o--------------------------------------------------------------------
     o  YOU
     |  Check the failing parser test.
     |
     o  KIRO
     |  The quoted path reaches the parser correctly. I'm investigating
     |  the workspace resolution step.
     |
     !  [NEEDS REVIEW] Request @1
     |  /request @1 to inspect the full request and offered choices
     |
  ---o--------------------------------------------------------------------
     TO: Kiro [RUNNING] > _
     Left/Right session  |  PgUp/PgDn scroll  |  /help
```

The companion and crystal lantern give the top of the screen a friendly, game-connected identity. The moss trail runs beside the conversation as a narrow gutter: stones mark speaker changes, and `!` draws attention to an actual pending review. Body text stays in a wide, consistent column. `*` marks unread activity. `RUNNING` reflects the active turn, while `NEEDS REVIEW` identifies its pending request; the app must display only states actually reported by the provider and manager. Drafting can remain available while running, but the user must wait until the session is ready before sending another prompt.

**Activity trail — proposed inbox view:**

```text
     /\_/\        .-.
    ( o.o )      /<> \     COF-AI  /  ACTIVITY TRAIL
     > ^ <       | * |     Follow the trail of your agents' work.
      .  *  .    '---'     project: Cof-Ai   /requests
  ---o--------------------------------------------------------------------
   > o  KIRO [RUNNING]                                selected
     |  Last task: inspect parser failure
     !  [NEEDS REVIEW] Request @1  /request @1
     |
     o  CODEX [RUNNING] *                             1 unread
     |  Last task: investigate tests
     |
     +  [COMPLETED TURN] Kiro - inspect parser failure
        A completed turn is not proof that the task was verified.
  ---o--------------------------------------------------------------------
     TO: Kiro [RUNNING] > _
     Left/Right session  |  /requests  |  /help
```

The current `/inbox` opens a live activity trail and `/back` returns to the transcript. The mockup remains a visual target; the current trail shows pending-review counts rather than individual request rows, and `/requests` lists the requests for review. Selecting a session changes the composer recipient; viewing an entry does not send a prompt or approve a request. The activity shows recorded events; it does not claim to verify the agent's work or invent timestamps.

**Color and material:** use `#10182B` indigo as the intended dark canvas; `#F3EAD3` cream for conversation text; `#94E2D5` cyan for the crystal, speaker names and the active conversation seam; `#B7C7A0` moss for the trail; and `#FFC45D` amber for the selected marker and review attention. Use `#F38B75` coral only alongside explicit error or denial text. Proposed contrast ratios against the indigo canvas are in the shared table above. The terminal's actual theme may differ, so let users disable color or use their own background.

**Responsive behavior:**

- At 80 columns, keep the companion, lantern and narrow trail in the default view above. At widths of roughly 110 columns or more, an optional activity rail may appear beside the transcript, provided the message area remains readable and the selected composer stays unambiguous.
- Below 60 columns, collapse the header to the companion and one compact status line; keep a one-character trail where space permits. Keep the composer and selected status visible. At 40 columns, keep a pending review discoverable without truncating its details; `/request @1` opens the full scrollable request.
- At short heights, reduce the header to one line and then drop the ornament only if necessary to preserve the conversation and composer. Page Up/Down continues to reach older output. Preserve the selected recipient when switching between transcript and inbox views.
- All artwork uses single-column ASCII characters and can be disabled. Status words, selected `>`, and unread `*` remain meaningful without color. No blinking or motion is needed.

**40-column fallback:**

```text
 /\_/\  COF-AI  > Kiro [RUNNING]
 (o.o)  Codex [RUNNING] *  /inbox
 --o-----------------------------------
   o YOU   Check the parser test.
   | KIRO  Investigating workspace paths.
   ! [NEEDS REVIEW] @1  /request @1
 --o-----------------------------------
   TO: Kiro > _
   Left/Right switch  |  /help
```

**Why this combination:** it keeps Crystal Relay's reading space and clear speaker hierarchy, while Mosslight's companion and trail are present from the first screen. The fuller trail supports orchestration without requiring a character sheet to occupy every conversation.

## Interaction and implementation guardrails

- Target an 80×24 terminal first; below that, prioritize selected agent, status, message area, composer and a concise help line. Do not rely on emoji or box-drawing width; offer ASCII borders and test 40-column layouts.
- These illustrations use single-column ASCII and work without Unicode or color. The lantern, brass telescope, cavern crystal, fox, and one-eyed robot emblem reference the game's supplied art. Color may tint the motifs in their direction's accent, but it is never needed to understand the screen.
- At short heights, remove the decorative art first; at narrow widths, collapse the Observatory rail and hide art that crowds the recipient, review requests, conversation, or composer. Never truncate approval details to preserve decoration. A 40-column Lantern Post sketch:

  ```text
  COF-AI  [INBOX 2]
  > Kiro [READY] | Codex [RUNNING] *
  --------------------------------------
  KIRO  I found two failing tests.
  [NEEDS REVIEW] @1  /request @1
  --------------------------------------
  TO: Kiro
  > _
  Left/Right switch | /help
  ```
- Keep an accessible plain-text/no-color option and text status labels. Verify contrast using the effective terminal colors, including 16-color fallback; don't rely on color to indicate permission, completion, or error.
- Keep provider text and tool output sanitized before rendering. Avoid animation that moves a review target; never hide pending decisions in decorative art.
- The role, command permission and audit *panels* in these drafts are proposals. Preserve provider approval prompts and existing explicit review-before-send behavior when implementing them. The existing role and Cof-Ai command-policy slash commands are documented in the [CLI reference](../manual/cli-reference.md); a role recommendation does not grant permissions.
- The current application supports arrow switching, `/inbox`, `/requests`, `/request`, `/agent`, `/role`, `/run`, `/share`, `/send-share`, `/discard-share`, and `/help`. `/agent permissions` and `/agent audit` apply to Cof-Ai command callbacks for the selected session, separately from provider permissions. Verify actual terminal and provider behavior rather than treating these mockups as specifications of finished features.

**Current direction:** The user favors Crystal Trail with a stronger Mosslight presence. An initial terminal implementation now includes the companion, crystal lantern, trail and a separate activity view. It can load cached Rust-rendered pixel presets on compatible color terminals, and falls back to ASCII. The mockups remain a visual target; the current renderer uses terminal palette colors and does not force the pictured background.
