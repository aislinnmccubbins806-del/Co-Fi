# Cof-Ai roadmap and remaining CLI work

Updated November 29, 2026. This is a working checklist, not a release certification. See the [CLI reference](../manual/cli-reference.md) for current commands and [provider verification](../manual/provider-verification.md) for the evidence and limitations behind them.

The [completion audit](cli-completion-audit.md) maps the requested outcomes to evidence and separates unfinished implementation from account/environment-dependent checks. The overall goal remains incomplete.

## Active work order

1. Finish **core Cof-Ai**: launch/setup, Caffie and roles, session orchestration, policy/review/audit, workflows, Rust services, terminal interaction, custom game and release validation.
2. Then finish **optional integrations**: provider-specific live compatibility, creative editors, remote APIs and YouTube. Existing capabilities remain available with their current limitations.

The [phase checklist](cli-completion-audit.md) is authoritative. The original game remains core. Missing provider accounts or a CapCut test project no longer block the core milestone. Optional work remains outstanding; this is sequencing, not a claim that integrations are finished.

## Current verification

- Latest wheel: `.tools/clean-cli-install-0sgytd4u/wheels/cof_ai_companion-0.1.0-py3-none-win_amd64.whl`. Eighteen build/install checks passed, including real separate review consoles across workspace A/B/A and correct reuse. Includes updated Caffie guidance. Supersedes `_aa1x0z2`; see the [installed workspace-host record](../../journal/experiments/2026-11-29-installed-workspace-hosts.md).

- Earlier November 29 package is `.tools/clean-cli-install-_aa1x0z2/wheels/cof_ai_companion-0.1.0-py3-none-win_amd64.whl`, including `/verify start`. Eighteen report checks passed including build, plus installed real tmux handoff/setup/shutdown and cleanup. This supersedes the November 17 package references below. See the [installed direct-console record](../../journal/experiments/2026-11-29-installed-direct-review-console.md).

- Full regression after installed verification handoff: 651 Python tests total, 650 passed and one unavailable directory-symlink check skipped; complete Rust suite, 137 passed and one profile-dependent credential test ignored. Native integrations were enabled. These supersede older full-suite counts below; see the [current regression record](../../journal/experiments/2026-11-17-verification-host-full-regression.md).

- The latest `g_dx91c9` wheel includes the reviewed verification host and fixed probes. Seventeen install checks passed, with eight native binaries, twelve manuals and two probe hashes verified. Installed tmux denial/approval/report collection passed with a fake probe. Earlier source-only descriptions below are superseded for this capability; see the [installed helper record](../../journal/experiments/2026-11-17-installed-verification-host.md).

- Previous November 17 wheel: `.tools/clean-cli-install-g_dx91c9/wheels/cof_ai_companion-0.1.0-py3-none-win_amd64.whl`. All seventeen install checks passed. See the [installed helper record](../../journal/experiments/2026-11-17-installed-verification-host.md) for package verification. The earlier `21ixoiad` package is superseded. This is not full release certification.

- Six repeated installed Codex/OpenCode lifecycle cycles through Rust passed routing, explicit sharing, close/resume and follow-up turns using local model simulators. Test-host samples stayed at one Python thread and 159 handles. This is bounded stability evidence, not a diagnosis of earlier resource failures; see the [audit record](../../journal/experiments/2026-11-10-completion-audit.md).

- Full regression after Craft Anything and workflow cleanup visibility: 644 Python tests, 643 passed and one unavailable directory-symlink check skipped; complete Rust suite, 128 passed and one normal-profile credential check ignored. Native integrations and installed OpenCode startup were enabled; these checks do not establish authenticated model behavior. The unchanged custom game last passed all thirteen tests. See the [workflow regression record](../../journal/experiments/2026-11-10-workflow-release-regression.md).
- Refreshed standalone wheel with seventeen Craft adapters, local image browsing and workflow cleanup reporting: seventeen fresh-install checks passed, including provider-free `/manual` access. Seven native binary hashes and twelve manual hashes match the selected build. Installed real tmux passed guided setup, API preview and bounded workflow execution; earlier image/report routing coverage remains documented separately. See the [latest release record](../../journal/experiments/2026-11-10-workflow-release-regression.md) and [image verification](../../journal/experiments/2026-11-10-investigation-wheel.md) for scope and limitations.
- Craft Anything now has a Rust adapter for bounded local PNG comparison, separate investigation projects, evidence-linked notes and reviewed Markdown reports. Native hub integration passed; see the [verification record](../../journal/experiments/2026-11-10-craft-anything-adapter.md). CapCut and the live-account/visual/release gates below remain open. Historical checkpoint notes are retained at the bottom of this document.
- Installed terminal input checks passed for exact once-only delivery of a 665-character prompt, immediately queued setup after agent close, four terminal sizes and plain-mode review controls. The earlier partial-command observation was not reproduced; its cause remains unproven. See the [input investigation](../../journal/experiments/2026-11-10-terminal-input-burst.md).

## Available to try

- Native PdfCraft repair is in progress: an independently written workspace-anchored Rust resolver passed seven tests and bounded implementation review. It is not integrated into the installed app; a buildable source checkout and native roundtrip verification remain required. See the [repair record](../../journal/experiments/2026-11-30-native-path-repair-candidate.md).

- Fixed installed review-host routing after a workspace switch: hosts are tracked per queue root without interrupting other reviews. Caffie now recommends direct console launch. Ten handoff and five Caffie tests passed; the `0sgytd4u` wheel now includes this follow-up and passed installed workspace switching. See the [workspace-routing record](../../journal/experiments/2026-11-29-review-host-workspaces.md).

- `/verify start` now opens a separate Windows review console directly from Cof-Ai, retaining Rust-owned explicit review and one-shot execution. Nine focused tests and a real empty-queue console launch passed. The November 29 wheel includes this command. See the [direct-launch record](../../journal/experiments/2026-11-29-direct-review-console.md).

- `/verify list` now shows bounded local verification request IDs and states without execution. Invalid evidence and partial listings are labeled. Rust/frontend tests and real tmux pending/denied/completed checks passed; the real Kiro request is now unknown after its review host exited without a result. See the [November 17 record](../../journal/experiments/2026-11-17-verification-request-list.md).

- Source and installed verification handoff: `/verify host` displays a normal-PowerShell host launch; `/verify request kiro-startup` or `codex-startup` queues a fixed startup check; `/verify status ID` reads the result. Rust owns validation, one-shot claims, process ownership and report handling. The separate host requires explicit `RUN ID`/`DENY ID`; no model prompts or arbitrary commands are supported. Source and installed real tmux denial/approval passed with a fake probe. See the [installed helper record](../../journal/experiments/2026-11-17-installed-verification-host.md).

- `/manual` lists shipped documentation; `/manual getting-started`, `/manual cli-reference` and other named topics open it in the terminal. It works without a provider and during guided setup, reads application resources rather than project-controlled files, and sends nothing to a model. Caffie now directs users to this command.

- Local image browser: `/image --list [DIRECTORY]` shows bounded workspace PNG/JPEG candidates with metadata or attachment rejection reasons, without uploading. Rust performs file checks; Caffie guidance explains how to proceed to explicit inspection/submission/comparison. Eleven image tests and real tmux provider-fixture routing passed; live model vision remains unverified. See the [browser record](../../journal/experiments/2026-11-10-local-image-browser.md).

- Existing agents can be registered as bounded helper tools, granted to API parents, or supplied to new ACP parents through an MCP server with `--tools`. Explicit `/workflow run` loops stop at a chosen done marker, a call limit, stop request or failure. Rust owns policy; actual MCP and tmux fixture checks passed. See [agent tools](../manual/agent-tools.md) for live-session scope and provider limitations; authenticated model compliance remains unverified.

- Free.ai presets and custom bearer-authenticated HTTPS JSON workflows are available through `/api`; chat workflows appear in guided `/new agent` setup. Rust owns network requests, explicit previews freeze one-off request contents, and no API tools or media downloads run automatically. Local native HTTP, Rust validation and tmux setup checks passed. Authenticated Free.ai generation, streaming, remote cancellation and remote API-session restoration are not claimed.

- The local terminal hub starts and switches between provider sessions, maintains an activity inbox, and supports explicit review and sending of shared context. The user has reported successful Kiro and Codex turns and switching between them.
- `/New Agent` opens guided provider, context/template, session creation, model and first-task setup; `/caffie` uses that same flow with her template selected. `/agent new` remains the direct-start form. Workspace-local saved roles can also be customized, reviewed and explicitly sent to an agent. A role's suggested permissions do not grant them.
- `/save-session` enables bounded local plaintext conversation logging; `/sessions` lists saved names and `/resume NAME` restores the provider session with separately labeled local history. Local history is not automatically sent to the provider. See the manual for retention and provider-specific restoration limits.
- On Windows, the Rust command backend supports per-session command policies, review and audit. ACP terminal callbacks are an explicit preview opt-in; they are not a guarantee that a provider uses Cof-Ai's command runner.
- Long or Unicode agent names now work with the command backend in local Rust and ACP fixture tests, with independent per-session policies. Installed-provider callback verification is still needed.
- The Crystal Trail interface, optional terminal art, and native local game are present. Consult the manual for controls, requirements and the distinction between finished behavior and design sketches.

## Historical combined release gates (superseded)

1. **Real tmux interaction checked.** Actual tmux 3.8 hosted Cof-Ai and two isolated ACP fixtures. A second client attached; command input, arrow switching, 40-column resizing, review and denial, wrong-session rejection, and shutdown were exercised. The repaired standard launcher also passed fresh socket creation, hub startup and shutdown in a deep temporary path containing spaces. The repeatable `python scripts\verify-tmux-startup.py` now also exercises Caffie template review, session creation, model selection and first-task delivery in real tmux, with protocol evidence that context and task are sent once after model selection. See the [startup record](../../journal/experiments/2026-11-04-real-tmux-startup.md) and [guided setup record](../../journal/experiments/2026-11-04-caffie-tmux-verification.md). These were fixture agents, not authenticated models.
2. **Verify installed providers and record results.** Follow the [verification guide](../manual/provider-verification.md) for the providers and features the user wants to use, including live permission requests, restoration, cancellation and explicitly shared context. A local simulator or fixture is not proof of an authenticated service. Do not test authenticated Claude without the user's account authorization.
3. **Check real provider command callbacks.** Exercise opt-in ACP command review, denial, execution, cancellation and cleanup with an installed provider that actually sends these callbacks. OpenCode's simulated shell tool did not send one. Test Kiro's optional writable-pipe extension separately; it is not a pseudoterminal.
4. **Resolve outstanding platform and lifecycle uncertainty.** Investigate the intermittent Windows temporary-workspace cleanup failure and verify directory symlink handling where the operating system permits it. Check the command-validation contract on other supported platforms before claiming cross-platform coverage.
5. **Complete release usability and verification.** Exercise first-run installation and launch from a clean environment, review the selected terminal design at narrow and normal dimensions with and without color, run the appropriate full test suites, and update the manual and journal with actual results. The one-word launcher has local Windows fixture coverage and an interactive pseudo-terminal check for Unicode and special-character installation paths; wider environments remain unverified. Recheck the game and CLI together for the intended demo.

The original project milestones also include the read-only project sweep, quest planner, local game and game bridge. Their presence does not imply that every release and demo check has been completed. Provider discovery and manual handoff in the separate `companion` command remain non-executing; the interactive hub can launch providers after explicit user commands.

## Native creative tools

- TextureCraft is connected through `/app new texturecraft painter`: built-in meshes, fixed-viewport painting, fill layers, project saves, PNG maps and embedded-texture GLB exports. Native pixel checks passed; custom viewport stamping did not change pixels and remains unresolved/unexposed. Imports, baking, preview rendering and broader controls remain open. See the [verification record](../../journal/experiments/2026-11-10-texturecraft-adapter.md).

- MaterialCraft is connected through `/app new materialcraft material`: procedural templates, six editable node types, package saves and PNG material maps. Native hub and real tmux approval/denial tests passed with independently decoded map changes. Paths use native workspace-relative forward slashes; imports, 3D previews and wider nodes/formats remain open. See the [verification record](../../journal/experiments/2026-11-10-materialcraft-adapter.md).

- EffectCraft motion creation is connected through `/app new effectcraft animator`: bounded composition/text/solid/shape commands, transform animation, inspection, project saves and PNG frames. Native tests and real tmux review/denial plus decoded frame comparisons passed. Existing-project imports, effects and video rendering remain open. See the [verification record](../../journal/experiments/2026-11-10-effectcraft-adapter.md).

- [x] Rust Blender scene planning, immutable reviewed input, explicit execution approval, native scene and PNG creation.
- [x] Application helper sessions and structured agent-tool delegation, with real denial and creation tests.
- [ ] CapCut disposable blank-project inspection, native creation and successful editor reopen verification.
- [ ] Authenticated parent-model creation workflow and visual artifact review.

See [creative application manual](../manual/creative-apps.md).


- [x] Keyboard request review panel with explicit selection, typed Other answers for questions, and stale-request invalidation.
- [x] Lightweight terminal reply formatting, preserving raw copied/logged text.
- [x] Discover ArtCraft suite CLI executables; inspect native help for four app interfaces.
- [x] Scoped DesignCraft, PhotoCraft and SolidCraft MCP helpers with real creation/save/reopen/export fixtures and interactive approval tests.
- [x] Initial scoped adapters for all seventeen detected Craft CLIs, with native hub integration tests. Supported operations vary by app; detection alone is not evidence for an unexposed operation.
- [ ] Broader FilmCraft editing/imports; authenticated parent-model and visual review checks.

FilmCraft now has a reviewed creation adapter through `/app new filmcraft NAME`. Real hub tests passed for native creation, save, PNG export, denial, outside-path rejection and consumed-approval replay rejection. Separate native fresh-process reopening passed. Project opening/imports, broader editing/export formats and visual review remain unfinished. See the [native test record](../../journal/experiments/2026-11-10-filmcraft-native.md).


## YouTube workflow

- [x] Rust service, Desktop OAuth/PKCE implementation, private uploads, explicit resume/status and separate reviewed publication.
- [x] Terminal setup/doctor/account controls and agent-tool helper integration.
- [x] Local protocol fixtures and real hub preparation/approval test without Google calls.
- [ ] Windows DPAPI verification in the normal user profile (restricted-session check fails closed).
- [ ] Google client creation, live consent and read-only channel identity verification.
- [ ] Human-approved private video upload/processing and separately approved public publication.

See [YouTube manual](../manual/youtube.md).



- Image comparison: `/image --compare REFERENCE RESULT -- QUESTION` sends two to four ordered workspace previews in one turn. Rust enforces the aggregate 400 KiB limit before submission; Codex/ACP adapters and Caffie guidance updated. Automated routing/rejection tests and real tmux ACP/Codex fixture checks through the Rust service pass; authenticated visual interpretation remains unverified. See the [image comparison test record](../../journal/experiments/2026-11-10-image-comparison.md).



## Historical verification records

The entries below describe earlier checkpoints and may be superseded by the current supported-app list and linked later records. They are not additional claims about the current build.

- Broad regression passed 631 Python tests with one directory-symlink skip (632 total). Rust passed 124 tests with one profile-dependent check ignored after a documented loopback-test timing adjustment and single-job retry following paging-file exhaustion. CAD wheel passed 16 install checks and installed tmux creation/review/export/cleanup. See [current regression/release record](../../journal/experiments/2026-11-10-cad-release-regression.md).

- CADCraft passed real tmux geometry/text creation, keyboard save denial/approval, checked DXF/SVG/PNG outputs, local inspection and cleanup. See [CAD terminal follow-up](../../journal/experiments/2026-11-10-cadcraft-adapter.md). Packaging, visual precision, imports and live-model work remain open.

- Added CADCraft reviewed creation with bounded geometry/text/undo/redo and DXF/SVG/PNG saves. One focused Rust test and all thirteen native Craft hub tests passed, including schema checks, denial and output content/signatures. See [CAD adapter evidence](../../journal/experiments/2026-11-10-cadcraft-adapter.md). Native roots, imports, visual/tmux/live-model and refreshed packaging remain open.

- CADCraft native discovery and disposable roundtrip passed: lines/circle/text, DXF save/fresh-process reopen, SVG parsing and PNG signature. See [CAD evidence](../../journal/experiments/2026-11-10-cadcraft-discovery.md). No native file roots are advertised; a restricted reviewed adapter remains to be implemented. CADCraft is still detected-only.

- Refreshed the wheel with FigCraft and LightCraft: 16 install checks and seven native hashes passed. Both installed helpers passed combined real tmux creation/editing, review denial/approval, export, inspection and cleanup. Full Rust suite: 123 passed, one profile-dependent test ignored. See [release follow-up](../../journal/experiments/2026-11-10-refreshed-release-wheel.md#figcraft-and-lightcraft-release-follow-up). Visual, authenticated-service and remaining checklist gates stay open.

- LightCraft passed real tmux import, keyboard export denial/approval, decoded brightness change, source preservation, local inspection and cleanup. See [terminal follow-up](../../journal/experiments/2026-11-10-lightcraft-adapter.md). Native root, visual, persistence, packaging and live-model limits remain open.

- Added LightCraft's reviewed PNG/JPEG import, bounded tone editing and PNG export adapter. One Rust validation test and all twelve native Craft tests passed, including denial, decoded brightness change and source preservation. See [adapter evidence](../../journal/experiments/2026-11-10-lightcraft-adapter.md). Native roots are not advertised; terminal, packaging, visual and live-model checks remain open.

- LightCraft native discovery and a disposable exposure-edit probe passed: source preserved, two 64x64 PNG exports and decoded pixel brightness increase. See [native evidence](../../journal/experiments/2026-11-10-lightcraft-native-discovery.md). No native roots are advertised; a restricted reviewed adapter is still needed. LightCraft remains detected-only in Cof-Ai.

- FigCraft passed real tmux SVG/text creation, keyboard save denial/approval, PNG export, local image inspection and cleanup. See the [adapter terminal follow-up](../../journal/experiments/2026-11-10-figcraft-adapter.md). Installed-wheel and visual/live-model checks remain open.

- Added FigCraft dedicated design tools with tool-aware SVG/file-path checks and scalar style schemas. One focused Rust test and all eleven native Craft hub tests passed, including vector/text creation, denied save, fresh-process reopen and PNG export. See [adapter evidence](../../journal/experiments/2026-11-10-figcraft-adapter.md). Visual, tmux, live-model and installed-wheel checks remain open.

- FigCraft headless MCP initialization and tool discovery passed with documented automation roots. Identified SVG-data `path` versus file `path` and document-selector validation requirements before exposing tools. See [discovery evidence](../../journal/experiments/2026-11-10-figcraft-discovery.md). FigCraft remains detected-only; CapCut awaits confirmation of the disposable empty test project.

- Rebuilt the Windows wheel with DeckCraft and the stale-helper fix. All 16 install checks passed with seven native hashes recorded; the installed Caffie regression and real tmux DeckCraft create/save/export/inspection/shutdown checks passed. See the [release follow-up](../../journal/experiments/2026-11-10-refreshed-release-wheel.md#deckcraft-and-caffie-refresh-follow-up). Live-account, visual and clean-machine verification remain open.

- Fixed Caffie refresh regranting an already registered helper in disconnected/error state after revocation. Five Caffie and eight delegation integration tests passed; recovered helpers can be granted with a new explicit refresh. See [stale-helper evidence](../../journal/experiments/2026-11-10-caffie-stale-helper-refresh.md). Existing wheel builds predate this fix.

- DeckCraft passed real tmux slide/image creation, save denial/approval, PNG export/local inspection and cleanup. Additional native tests verified table content and chart title after save/reopen. See [DeckCraft terminal/data evidence](../../journal/experiments/2026-11-10-deckcraft-tmux.md). Visual fidelity, live authoring and the rebuilt wheel remain open.

- Added the scoped DeckCraft presentation helper. Ten native Craft hub tests passed; eight Rust Craft tests passed. An additional image-insertion test passed with a complete PNG fixture, verifying PPTX text/media, fresh-process reopen, PNG export, source preservation and denied/outside writes. See [DeckCraft evidence](../../journal/experiments/2026-11-10-deckcraft.md). Visual layout, tmux, live authoring and refreshed wheel remain open.

- The refreshed installed wheel passed plain/no-color tmux checks across four sizes, including image delivery and complete permission review at 40x12. Captures contained no SGR styles; shutdown and cleanup passed. See [plain terminal evidence](../../journal/experiments/2026-11-10-installed-plain-terminal.md). Screen-reader and wider theme/font validation remain separate.

- Installed GridCraft passed real tmux keyboard review for workbook data/formula creation, denied/approved XLSX save, CSV total verification and clean shutdown. See [GridCraft terminal evidence](../../journal/experiments/2026-11-10-gridcraft-tmux.md). Imported-workbook and visual checks remain open.

- Refreshed the native Windows wheel with current creative/image services. All 16 fresh-install checks and installed-copy tmux setup/image/layout/review/shutdown checks passed; seven bundled native binary hashes match the selected release build. The install verifier now checks those hashes for future builds. See [refreshed package evidence](../../journal/experiments/2026-11-10-refreshed-release-wheel.md). Clean-machine prerequisites and authenticated services remain open.

- Current broad regression: 627 Python tests, 623 passed and four skipped. Three art skips were covered by a separate eight-test passing run; directory symlinks remain unavailable. Rust passed 121 tests with one normal-profile credential test ignored; all 13 game tests passed. See [current regression evidence](../../journal/experiments/2026-11-10-creative-image-regression.md) for the launch configuration correction and exact scope. This supersedes earlier aggregate counts without closing live-account or release gates.

- Local `/image --inspect PATH` reports bounded PNG/JPEG metadata without a model call. Nine image-command tests and two Rust image tests passed. Real tmux verified inspection without provider prompts, ACP/Codex ordered image delivery, four layouts, review denial and shutdown. See [image inspection evidence](../../journal/experiments/2026-11-10-local-image-inspection.md). Authenticated visual reasoning remains unverified.

- Added GridCraft creation-only workbook tools with Rust range/formula/export checks. The native test verified XLSX formula storage, CSV total 10, review denial and scope rejection; all nine Craft hub tests passed. See [GridCraft evidence](../../journal/experiments/2026-11-10-gridcraft.md). Native file roots are not advertised; imports, visual review and live model delegation remain open.

- Combined real tmux WordCraft/SoundCraft review and exports passed. Independent review found malformed native replies could be misclassified after sending; Rust now closes the connection, records unknown outcome and refuses further calls. Seven Rust failure-path checks and eight native Craft hub tests passed. See [terminal and reply-validation evidence](../../journal/experiments/2026-11-10-wordcraft-tmux-and-reply-validation.md).

- Added WordCraft dedicated document/text tools with reviewed creation, selection/replacement, save/open and export. Five Rust checks and eight native Craft hub tests passed, including DOCX XML content, fresh-process reopen, denied save and PDF/PNG signatures. See [WordCraft evidence](../../journal/experiments/2026-11-10-wordcraft.md). Visual layout and live model delegation remain open.

- Fixed the game command opening a window for --help or unknown options. Argument validation, missing-Tk guidance and caller-relative source-launcher workspaces are now checked by 13 engine tests and two launcher tests. See [command behavior evidence](../../journal/experiments/2026-11-10-game-command-contract.md).

- FilmCraft discovery now exposes its seven supported command contracts and required parameters while retaining native schema constraints. Live-schema rejection checks and all seven Craft hub integration tests passed. See [FilmCraft schema evidence](../../journal/experiments/2026-11-10-filmcraft-schema.md).

- SoundCraft tool discovery now advertises the same restricted command enum enforced by Rust, while retaining native schema constraints. Five Rust tests and seven native Craft hub tests passed. See [schema evidence](../../journal/experiments/2026-11-10-soundcraft-schema.md).

- Real tmux SoundCraft review passed for audio import, denied/approved native save and non-silent WAV export, followed by normal shutdown and cleanup. See [audio terminal evidence](../../journal/experiments/2026-11-10-soundcraft-tmux.md). Listening review and live model delegation remain open.

- Added a scoped SoundCraft helper for audio import/mixing, session save/reopen and WAV export. Native denied-action/path checks, a non-silent quarter-second export and seven Craft hub tests passed. See [SoundCraft evidence](../../journal/experiments/2026-11-10-soundcraft.md); listening review and live model delegation remain open.

- The installed native-enabled wheel passed real tmux guided setup, ACP/Codex single/comparison image delivery, four layouts, explicit review denial, setup cancellation and clean shutdown without source/resources copied into the test workspace. See [installed terminal evidence](../../journal/experiments/2026-11-10-installed-tmux.md). Existing Git Bash/tmux dependencies and local fixtures do not prove clean-machine or authenticated-service behavior.

- The standalone wheel now includes the custom game, sprites and five backgrounds, launched with `cof-ai-game`. All 15 fresh-install checks passed, including real Tk frame loading and the installed quest workflow with project-module shadow protection; all nine source game tests passed. See [installed game evidence](../../journal/experiments/2026-11-10-installed-game.md). Human visual review and clean-machine prerequisites remain open.

- The standalone wheel passed real Blender creation through the installed Hub, using its packaged bridge after source relocation. Denial produced no output; approved creation produced a native scene, PNG and checked manifest. All 14 installation/creation checks passed. Image viewing was denied, so visual review remains open. See [installed Blender evidence](../../journal/experiments/2026-11-10-installed-blender.md).

- A standalone Windows wheel now bundles seven native services, role templates and Blender resources. Installed `cof-ai`/`coff-ai` commands, role persistence, Rust fixture startup and image packaging passed after moving copied source away; 141 focused source tests passed. See the [standalone-wheel record](../../journal/experiments/2026-11-10-standalone-wheel.md). Clean-machine prerequisites, game packaging and authenticated services remain open.

- The current full integration-enabled Python suite passed 618 tests with one skip (619 total). The offline Rust suite passed 116 with one normal-profile credential test ignored; all nine custom-engine tests passed. This supersedes the earlier stale-fixture failure for the tested current tree. See the [integrated regression record](../../journal/experiments/2026-11-10-integrated-regression.md); live-account, visual, packaging and platform requirements remain open.

- Four real hub/Rust-service lifecycle cycles with local protocol fixtures returned to one Python thread and 143 host handles after each close, with no observed growth. See [resource-check evidence](../../journal/experiments/2026-11-10-rust-lifecycle.md). Installed-provider and machine-wide resource behavior remain separate requirements.

- Built hub installations now prefer Rust provider I/O, honoring explicit environment selection and retaining explicit Python selection. No runtime failure causes automatic fallback. Installed OpenCode startup/resume and real tmux ACP/Codex images/review passed through Rust. A 616-test integration run found one stale environment-selection fixture, corrected and verified by 17 focused tests. See [Rust default evidence](../../journal/experiments/2026-11-10-rust-provider-default.md) for counts and remaining live-service limits.

- Real tmux now covers native PdfCraft creation, save denial/approval and text export alongside VectorCraft drawing/save. Fixed a verifier race that matched another agent?s ready label; readiness checks now identify the selected recipient. See [PDF terminal evidence](../../journal/experiments/2026-11-10-pdfcraft-tmux.md).

- `/doctor` now reports unavailable Windows profile lookup for Codex-only setups and supplies alias-aware startup probe commands. Codex home-related disconnects distinguish this from ordinary home configuration errors. Seventeen home/diagnostic tests and two probe tests passed. See [diagnostic update](../../journal/experiments/2026-11-10-codex-diagnostics.md).

- Installed Codex starts but closes before initialization in the current restricted environment; no model prompt was sent. Added a bounded normal-terminal startup probe and Rust-validated `codex_startup` report support. Four Python tests and three Rust validation tests passed. See [Codex probe evidence](../../journal/experiments/2026-11-10-codex-startup-probe.md); normal-profile and vision checks remain open.

- PdfCraft image-source creation now has native two-page save/reopen/PNG export evidence, with source preservation and mixed-source/outside-folder rejection. Six Craft hub tests passed. See [PDF image workflow](../../journal/experiments/2026-11-10-pdfcraft-images.md); this is structural evidence, not visual review.

- Added the PdfCraft scoped document helper. Five native Craft hub tests passed, including real two-page PDF creation/edit/save/fresh-process reopen/text export and denial checks. Rust now validates plural image-source paths too; three focused Rust tests passed. See [PdfCraft evidence](../../journal/experiments/2026-11-10-pdfcraft.md). Imported-file fidelity, image-source creation and visual review remain open.

- Added the VectorCraft headless illustration helper with Rust-owned review and native workspace roots. Real creation/save/PNG export/fresh-process reopen, four hub integration tests and native drawing/save/denial through real tmux passed. A bounded independent adapter review found no actionable defect. See [VectorCraft evidence](../../journal/experiments/2026-11-10-vectorcraft.md); visual review and remaining Craft adapters stay open.

- Real tmux now covers the Codex image route via `--codex-images`: exact PNG bytes/question and selected thread reached a local app-server fixture, one turn completed, session switching and shutdown succeeded. See [terminal evidence](../../journal/experiments/2026-11-10-codex-image-tmux.md). Real Codex acceptance and authenticated vision are not established by the fixture.

- Installed OpenCode passed concurrent/sequential startup plus a new public-command save/close/resume check preserving its actual session ID. This uses disposable profiles without model prompts; authenticated history and active-turn behavior remain separate. See [OpenCode restoration evidence](../../journal/experiments/2026-11-10-opencode-resume.md).

- The previously skipped Blender hub integration passed separately, and the standalone reviewed creation verifier produced native scene/render/manifest artifacts. Image viewing was denied, so visual review is still open and has been requested. See [Blender evidence](../../journal/experiments/2026-11-10-blender-creation-check.md).

- After image and shutdown changes, the integration-enabled Python suite ran 605 tests: 600 passed, five skipped. The offline Rust suite passed 115 tests with one normal-profile DPAPI test ignored. A separate local YouTube preparation test passed. Exact skips and scope are recorded in the [full quality check](../../journal/experiments/2026-11-10-full-quality-check.md); authenticated service and remaining release requirements are still open.

- `/image` now maps packaged PNG/JPEG input to Codex app-server as well as supported ACP sessions. Six image-command tests and 19 Codex adapter tests passed; the installed app-server schema was inspected without a model call. Authenticated vision remains unverified. See [Codex image input](../../journal/experiments/2026-11-10-codex-image-input.md).

- Shutdown now continues remaining provider/backend cleanup after log, bridge or API cleanup failures, preserving the first error. Eleven failure-path tests and nine native log tests passed; real tmux image/layout/plain-mode setup and quit checks passed with temporary-directory removal. See [shutdown verification](../../journal/experiments/2026-11-10-shutdown-cleanup.md). This does not prove all Windows resource-exhaustion causes resolved.

- Image input now accepts PNG and baseline/progressive JPEG with Rust byte-format detection, bounded header parsing and unchanged workspace/size limits. Two Rust tests, five image-input tests and 32 ACP adapter tests passed. See [image expansion](../../journal/experiments/2026-11-10-jpeg-image-input.md). Authenticated vision remains unverified.

- The custom engine's nine tests passed, including all five deterministic routes, double jump and real Workbench-to-companion quest completion/export. Fixed stale quest actions after a failed Workbench refresh. See the [game/CLI record](../../journal/experiments/2026-11-10-game-cli-demo.md); human visual review and actual provider work remain separate.

- Current restricted-profile probes still block Kiro initialization and Windows credential encryption for YouTube. Local YouTube preparation/review checks pass; normal-profile output has been requested. These are unresolved environment-dependent requirements, not completed live-service checks. See the [profile verification record](../../journal/experiments/2026-11-10-profile-dependent-verification.md).

- A fresh virtual environment installed the copied editable CLI offline and passed entrypoint, role-template and init/sweep/quest/export checks. The copied launcher then opened the real hub and completed `/New Agent` and Caffie template review/cancel flows without starting a provider. See the [installation record](../../journal/experiments/2026-11-10-clean-cli-install.md). This uses existing host Python/build tools. A subsequent fresh-install check with copied Rust binaries passed automatic transport selection, doctor, persisted role creation, local ACP fixture startup and exact image packaging; see the [Rust installation record](../../journal/experiments/2026-11-10-clean-cli-rust-install.md). Clean-machine builds, game installation, authenticated providers and a standalone wheel remain outside this evidence.

- Real tmux layout checks now cover 80×24, 40×24, 40×12 and 110×30, including plain/no-color output and a long pending request at 40×12. Fixed review paging that skipped details in short windows and long Other-answer typing that hid the current suffix. See the [layout record](../../journal/experiments/2026-11-10-terminal-review-layout.md). Theme/font-wide validation remains separate.

- The Windows launcher now supports `--help` and `--workspace PATH`, validates arguments and resolves relative workspaces from the caller's directory. Source/installed-shim tests and an actual Windows pseudo-terminal launch/workspace/quit check passed. See the [launcher record](../../journal/experiments/2026-11-10-launcher-options.md); clean-machine installation remains a separate release check.

- November 10 command audit fixed image and delegated-helper bypasses of guided setup, plus incorrect rejection reporting after a submitted helper task encountered a local logging error. The integration-enabled suite passed 591 tests with five skips; eight focused helper tests passed after the final setup guard. See the [audit record](../../journal/experiments/2026-11-10-release-command-audit.md) for exact test ordering and remaining verification limits.

- `python scripts/verify-tmux-startup.py --api --images` passed in real tmux on November 10: guided Caffie setup, model selection, first task, API configuration/request preview without network calls, a bounded helper workflow, exact PNG delivery to an ACP fixture, rejection of a missing image without a prompt, closing during setup, normal exit and temporary-directory removal.
- The driver now clears retained input before each new command. Failed commands intentionally remain editable in the CLI; appending the next command was a driver defect. Failure cleanup now attempts normal hub shutdown before terminating tmux. One subsequent clean run does not establish that all Windows cleanup races are solved.
- The user supplied a successful authenticated Caffie-to-PhotoCraft creation/inspection/save/export transcript on November 8. Artifact existence and PNG header checks were reported by the verifier; visual assessment remains open. See the [creation record](../../journal/experiments/2026-11-08-caffie-reviewed-creation.md).
- `/image "PATH.png" QUESTION` sends a bounded workspace PNG to the selected ACP session when it advertises image support. Real terminal/protocol delivery is verified with a local fixture; authenticated model vision and attachment support for other provider types remain open.
