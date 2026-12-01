# Cof-Ai completion checklist: core first, integrations second

Updated November 29, 2026 at the user's request. This is the active release checklist. The earlier combined audit is preserved below as historical evidence, not as the current release gate.

Core completion and integration completion are separate milestones. Optional integrations remain requested work; they are not deleted or marked complete by moving them here. Missing accounts, the unresolved Kiro probe, and CapCut setup do not block core development or a core-only release. Local protocol fixtures prove Cof-Ai behavior, not authenticated provider compatibility.

## Phase 1: core Cof-Ai

The supported release target under review is Windows. Python handles the interface; Rust owns policy, provider transport, API dispatch and native execution. Tests may use explicit local protocol fixtures; fixtures must never be presented as real AI models in the product. A live model still requires a configured provider.

| ID | Requirement | Evidence / next action |
| --- | --- | --- |
| C1 | Easy launch, workspace selection, `/agent`, `/New Agent`, helpful errors | Implemented; latest wheel build/install report has eighteen passing checks. Preserve exact command contracts and no-provider startup. |
| C2 | Caffie onboarding, customizable roles, reviewed context/template -> session -> model -> first task | Implemented; setup tests and prior installed tmux pass. Five Caffie tests pass after direct-host guidance update. Provider-specific model compliance belongs to I1. |
| C3 | Concurrent sessions, selected recipient, inbox, deliberate context sharing, saved logs and `/resume` | Implemented; protocol tests and six bounded installed Codex/OpenCode loopback lifecycle cycles passed. Restored local history stays distinct from remote provider state. |
| C4 | Per-agent policy, explicit request decisions, denial, stale-request protection, audit and workspace containment | Implemented in Rust with regression coverage. Keep unsupported directory-symlink coverage disclosed; do not claim all-platform containment. Actual provider callback adoption belongs to I1. |
| C5 | Agents as tools and bounded workflows with stop, limits and honest outcomes | Implemented; eight Rust-policy integration tests and installed tmux local workflow evidence. Task completion is not proof of correctness. |
| C6 | Rust transport and generic API plumbing; local image inspection and explicit image submission | Implemented and fixture-tested. Specific remote APIs and authenticated vision belong to I1/I3. Streaming/remote API cancellation/restoration remain unsupported, not silently promised. |
| C7 | Responsive Crystal Trail terminal: scrolling, following replies, input/paste, review, narrow/plain layouts | Current `0sgytd4u` wheel passed real tmux 80x24, 40x24, 40x12 and 110x30 plain layouts, full review details and exact 665-character input on November 29. Human font/theme/clipboard review remains a separate open usability check. |
| C8 | Lifecycle: bounded cleanup, disconnected/unknown outcomes, no blind retry, workspace-correct verification hosts | Implemented; full regression baseline plus targeted fixes. Latest wheel passed real A/B/A review-host switching. Historical resource-exhaustion cause remains unproven; bounded stability evidence is the supported claim. |
| C9 | Custom local game, project sweep, quests and CLI/game bridge | Implemented; all thirteen custom-engine tests passed again on November 29; latest installed frame/workflow checks also passed. Visible demo playthrough remains open; do not move this original product requirement into optional integrations. |
| C10 | Shipped help/manuals, installable package, current regression evidence and release limitations | Latest wheel `0sgytd4u` passed eighteen checks. Reconcile current full regression and document a core-only acceptance result after C7 and remaining usability review. Fresh venv evidence does not prove every clean machine. |

### Core finish queue

- [x] Separate core acceptance from optional account/editor prerequisites, retaining all original work.
- [x] Package direct review-console launch, workspace-specific hosts and Caffie guidance.
- [x] Verify the current installed wheel through tmux for layout, plain mode and long input (November 29, `0sgytd4u`; shutdown and cleanup passed).
- [x] Run current source regression: 654 total, 651 passed, one directory-symlink skip, two PdfCraft integration errors. Overall run failed; I2 tracks these errors. No core sign-off is inferred from the count.
- [ ] Complete/review the visible game and terminal demo, including clipboard behavior in the user's terminal.
- [ ] Record the core release decision, exact artifact and supported environment. Do not require I1-I4 to pass this milestone.

## Phase 2: optional integrations

Begin remaining integration work after core acceptance. Existing integrations stay available with accurate capability labels. Each integration is complete only when its own advertised workflow has matching evidence.

| ID | Integration | Current state and remaining work |
| --- | --- | --- |
| I1 | Kiro, Codex, OpenCode, Freebuff, Claude and other provider CLIs | Shared adapter code is core; vendor compatibility is separate. User supplied live Kiro/Codex and Caffie evidence. Authenticated resume/cancel/permission/share/vision matrix remains incomplete. Kiro request `28992-1794444533184251200` is unknown and must not be blindly retried. No authenticated Claude testing without account authorization. |
| I2 | Blender, seventeen Craft apps, CapCut | Native Blender/Craft creation and containment tests exist; supported operations vary by app. CapCut creation/control is unimplemented and needs a disposable empty project before inspecting its format. Broader FilmCraft editing and visual fidelity remain open. November 29 diagnosis corrected misleading JSON parsing errors: two native PdfCraft workflows reject in-scope paths in this restricted environment, also reproduced without the Cof-Ai adapter. Tests now report the native errors and remain failing; see the PdfCraft path-diagnosis journal. |
| I3 | Free.ai and other remote APIs | Generic Rust setup/preview/dispatch is core and locally tested. Authenticated generation, paid models, remote behavior and any new streaming/cancel/restore capabilities need separate implementation/evidence. |
| I4 | YouTube | Local OAuth/upload/review fixtures exist. Google client setup, consent, channel identity, private upload/processing and separately approved publication remain unverified. |

## Historical combined audit

The following audit explains earlier evidence and blockers. Its combined release-gate ordering is superseded by phases 1 and 2 above.

# CLI completion audit — November 10

The overall goal is **not complete**. This audit preserves the requested unified CLI, roles, orchestration, Rust backend, game, creative integrations and release checks. A passing fixture proves only the behavior it exercises. The [roadmap](feature-roadmap.md) retains the feature checklist; the [CLI reference](../manual/cli-reference.md) is the command inventory.

| Requirement | Current evidence | Remaining work |
| --- | --- | --- |
| Easy launch and unified setup (`cof-ai`, `coff-ai`, `/agent`, `/New Agent`) | Latest wheel passed seventeen fresh-install checks; installed tmux exercised guided context, model selection and first task. | Clean-machine prerequisites and visible first-run experience remain unverified beyond this Windows host. |
| Caffie and customizable roles | `test_agent_setup.py` covers reviewed template/context/model sequencing; `test_caffie_tools.py` covers grant revocation, stale helpers and bridge attachment. User supplied live Caffie onboarding and PhotoCraft results. | Live provider behavior must not be inferred from all fixture paths. |
| Multi-session routing, context sharing, history and `/resume` | Real installed Codex/OpenCode loopback driver exercises isolated prompts, explicitly sent shares in both directions, saved-name restore and follow-up turns. Earlier user evidence shows real Kiro/Codex responses and switching. | Authenticated restored context, cancellation, permissions and explicit sharing need matching live results. API and native helper restoration limitations remain documented. |
| Per-agent permissions and audit | Rust policy backend, explicit terminal review, denial, stale-request rejection and scoped helper integration are exercised by tests. | Installed provider command callbacks and Kiro's optional pipe extension still need actual callback evidence. Provider-owned permission controls are separate. |
| Agents as tools and bounded loops | Eight real Rust-policy integration tests cover grants, expiry/revocation, MCP proxy, API parent calls and feedback loops; installed tmux stops at a declared marker after one call. | Authenticated parent-model compliance remains unverified. Completion markers do not establish successful work. |
| Safe lifecycle and honest failure reporting | Full regression includes shutdown/submission failures; worker-allocation cleanup and unconfirmed-cleanup warnings have targeted regressions. | Historical Windows resource exhaustion and intermittent temporary-directory locking have no established root cause. Repeated lifecycle evidence is bounded, not a machine-wide leak proof. |
| Rust backend / Python interface | Rust services own command policy, provider transport, API requests, native creative dispatch and image validation; Python manages the terminal UI and orchestration. Eight native executables, including the verification host, are bundled and hash-checked. | Python provider fallback remains supported and explicitly identified; do not claim every operation runs in Rust. |
| Images and creative work | Seventeen scoped Craft adapters pass native hub tests; Blender has real local creation tests. Exact image bytes/order and reviewed native comparison reports passed installed tmux. User supplied a live Caffie → PhotoCraft creation/save/export run. | CapCut creation/control is unimplemented. Broader FilmCraft imports/editing, authenticated vision and visual artifact review remain open. Supported operations differ by app. |
| Free.ai and user-configured APIs | Rust local HTTP/validation tests, guided API setup, frozen preview/discard and API-parent tool integration are covered. | Authenticated generation and remote behavior are unverified. Streaming, remote cancellation and restoration are not claimed. |
| YouTube full workflow with approved publishing | Rust OAuth/PKCE, private upload/resume, separate publication review and terminal setup have local fixture coverage. | Google client/consent, normal-profile credential protection, channel identity, private upload/processing and separately approved publication need account-backed verification. |
| Terminal visuals and interaction | Installed real tmux passed four sizes, plain-mode styling, full short-screen review details, explicit denial, exact long input and queued setup after close. | Human visual review, font/theme behavior and universal clipboard behavior remain unverified. |
| Local custom game, project sweep and quests | Thirteen game tests previously passed; latest installed package passed artwork/frame smoke checks and game/companion workflow. | Visible console handoff and a human demo playthrough remain unverified. |
| Documentation and release | Source manual, journal and roadmap track current work. The `0sgytd4u` wheel includes workspace-specific review-console launch; eighteen build/install checks passed including real A/B/A workspace switching. Installed tmux handoff checks passed on the preceding November 29 build. Latest full suites: 650 Python passes/one skip and 137 Rust passes/one ignored check. | A fresh venv is not a separate clean machine. Directory-symlink coverage remains unavailable here. |

## Evidence to collect next

November 17 update: the reviewed host now ships in the native wheel. Installed queues use the selected workspace while probes come from application resources, with isolated Python imports. Installation and actual tmux approval/denial/report tests passed using fake probes; real startup/account evidence is still outstanding. See [installed host verification](../../journal/experiments/2026-11-17-installed-verification-host.md).

November 11: a reviewed Rust handoff now makes startup evidence collection practical from a user-launched normal-profile terminal. `/verify host`, `/verify request CHECK` and `/verify status ID` are available in the source checkout. The host requires per-request human review and supports only fixed Kiro/Codex startup checks. This is a new implementation path, not a claim that the external checks below are complete. See [verification host evidence](../../journal/experiments/2026-11-11-reviewed-verification-host.md).

1. **CapCut:** a disposable empty `CofAi-integration-test` project path supplied by the user, then bounded schema inspection and native creation/reopen work. Existing personal projects must not become templates implicitly.
2. **Provider callbacks:** a normal-profile Kiro session started with `/agent new kiro callback-check --terminal`, with an actual print-only terminal callback and explicit denial first. A provider's own shell tool is not a Cof-Ai callback. This request was previously outstanding; no matching result has arrived.
3. **Accounts and visual review:** Google setup/consent and specific publication approval, authenticated vision, and human review of the game/CLI/artifacts. These cannot be marked passed from local fixtures.

The inspection found no basis for calling the whole checklist finished. It also found no basis for inventing additional mandatory adapter operations merely because a native application's catalogue contains them. Unimplemented requested work remains separate from optional future expansion, and no existing requirement is dropped by this audit.

See [current regression/package evidence](../../journal/experiments/2026-11-10-workflow-release-regression.md), [installed image evidence](../../journal/experiments/2026-11-10-investigation-wheel.md), [input investigation](../../journal/experiments/2026-11-10-terminal-input-burst.md) and the historical [release audit](../../journal/experiments/2026-11-04-release-verification-audit.md).
