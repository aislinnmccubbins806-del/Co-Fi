# CLI reference

Use `/manual` in Cof-Ai to list shipped documentation, or `/manual getting-started`, `/manual creative-apps` and `/manual cli-reference` to read a topic. Page Up/Down scrolls the text. No provider is started and no document is sent to a model. This works before connecting an agent and during guided setup. Only named application manuals are read; files in the selected project cannot replace them. Repository evidence links in the documentation may require the source checkout.

## Project companion

The `companion` commands print UTF-8 JSON. Errors go to stderr and exit with code 2. Commands that target a project accept `--workspace PATH`; it defaults to the current directory.

```text
companion init [--workspace PATH]
companion sweep [--workspace PATH]
companion status [--workspace PATH]
companion next-quest [--workspace PATH]
companion accept QUEST_ID [--workspace PATH]
companion edit QUEST_ID [--title TEXT] [--description TEXT] [--completion-criterion TEXT]... [--workspace PATH]
companion skip QUEST_ID [--workspace PATH]
companion complete QUEST_ID [--workspace PATH]
companion block QUEST_ID --reason TEXT [--workspace PATH]
companion export [--format json] [--workspace PATH]
companion history [--workspace PATH]
companion providers
companion handoff [--provider claude|codex|opencode|kiro] [--workspace PATH]
```

- `init`: create per-user app-data configuration for a canonical workspace.
- `sweep`: inspect root `TODO.md`/`TASKS.md` (max 128 KB each) and bounded Git metadata; write normalized local state.
- `status`: print latest project state and quest.
- `next-quest`: return the current proposed, accepted, or blocked quest, or create one deterministic evidence-linked quest.
- `accept`, `skip`, `complete`, `block`: record an explicit transition for the current quest ID. Completion records a UTC timestamp. Block requires a reason.
- `edit`: revise a proposed, accepted, or blocked quest's title, description, and/or criteria. Quest text is stored as inert data and never executed.
- `export`: return `{ "projectState": ..., "quest": ... }` for the desktop game.
- `history`: show completed and skipped quest events for this workspace.
- `providers`: show known provider command paths using path lookup only (`claude`, `codex`, `opencode`, and `kiro-cli`); it never starts a provider.
- `handoff`: print a small context bundle for the user to review and copy manually. It excludes the workspace path and never starts a provider or sends data.

The `companion` commands do not invoke coding-agent CLIs or run task text as a command. Provider availability inspection and manual handoff output are non-executing features.

## Terminal hub

Run `cof-ai` from a project directory after installing the Windows launcher, or run `.\cof-ai.cmd` from this repository. The hub is interactive; its slash commands are not JSON-producing `companion` commands. Ordinary text goes to the selected session. Left and Right change sessions, Up and Down recall accepted slash commands, Page Up and Page Down scroll, Home jumps to the oldest retained output, End returns to the latest output, and Ctrl+U clears the composer. Native Windows console input also supports vertical mouse-wheel scrolling when the terminal host forwards it. Quick Edit is disabled while the native reader is active and the prior input mode is restored on exit. Recalled commands require Enter to run. Up to 50 commands per live session are held in memory only, including any arguments; ordinary prompts are not added. Unsent drafts and command history stay with their live session and are discarded when it closes or the workspace changes. Enter `//TEXT` to send a message beginning with a literal slash.

Rejected input stays in the composer for editing. Use Ctrl+U to clear it before entering a different command.

The header shows a `/requests` reminder whenever any live session has a pending permission or question; the list identifies its owner.

The list puts the session-scoped handle first and shortens long provider IDs for display only. Decisions still use the complete original provider ID internally.

| Command | Effect |
| --- | --- |
| `/help` | Show hub controls from the beginning; use Page Down to read the rest. |
| `/new agent [PROVIDER] [NAME]` | Guided setup: provider, context or template, review, create session, choose model, first task. Nothing is sent until the first task or `/setup start`. |
| `/setup [provider PROVIDER [NAME]\|context TEXT\|template NAME\|skip\|create\|model ID\|default\|start [TASK]\|cancel]` | Inspect or advance guided setup. Cancel discards staged context but leaves any already created session open. Template instructions are session-local; no saved role or permission change is created. |
| `/agent new PROVIDER [NAME] [--model MODEL] [--terminal\|--terminal-input] [--role ROLE]` | Direct start. `/New Agent` with advanced flags retains this behavior. `--terminal` opts an ACP session into experimental Windows Rust command callbacks with closed stdin. `--terminal-input` opts into writable pipes and Kiro-compatible input requests for every hosted terminal; `--role` stages a role for review. |
| `/agent new claude [NAME] [--model MODEL] --trust-workspace` | Start the Claude preview for a trusted project, optionally requesting a startup model; its headless mode skips its own workspace trust dialog. |
| `/agent`, `/agent list`, `/agent select NAME`, `/agent close [NAME]` | List, select or close live sessions. Closing another named session preserves the selected recipient and its draft. |
| `/agent permissions [ask\|automatic\|user-only]`, `/agent audit` | Inspect or set the selected live session's Cof-Ai command policy, or view its in-memory audit. These apply to Cof-Ai callbacks, separate from provider permissions. |
| `/transport`, `/transport python`, `/transport rust [SERVICE_PATH]`, `/transport environment` | Inspect existing session transports or select the transport for subsequently started or resumed sessions. Built installations prefer Rust on hub startup; source-only installs use Python. Explicit environment configuration takes precedence. Rust remains experimental; existing sessions and permissions remain unchanged. |
| `/art [status]`, `/art crystal "PATH"`, `/art default` | Inspect, load a custom crystal, or restore the built-in art for this hub run. Paths are relative to the workspace. Color-capable Unicode terminals and the Rust renderer are required; see the user guide for grid dimensions. |
| `/run [--timeout SECONDS --] EXECUTABLE [ARGUMENTS...]`, `/run-cancel` | Run a directly submitted user command in the selected session, or request its cancellation. Arguments are passed directly; no shell is inserted. The default timeout is 300 seconds; explicit values range from 1 to 3600 seconds. |
| `/role templates`, `/role template TEMPLATE`, `/role list`, `/role create NAME TEMPLATE`, `/role show NAME` | Browse and preview starter character sheets, then create and inspect workspace-local role definitions. Previewing does not create a role or change permissions. |
| `/role set NAME FIELD VALUE`, `/role remove NAME` | Edit an individual role field or remove a role definition. |
| `/role prepare NAME`, `/role review`, `/role apply`, `/role status`, `/role discard` | Stage or redisplay instructions for the selected session, explicitly submit them, check the last submitted role's recommendation and current Cof-Ai command mode, or discard the draft. Submission does not prove provider acceptance or compliance. Permissions do not change. |
| `/request-env ID` | Explicitly display environment values for a pending Cof-Ai terminal command; values may include credentials and remain in session scrollback. |
| `/inbox`, `/back` | Open the live activity trail or return to the selected conversation. The trail shows session statuses, tasks, unread indicators and pending-review counts. |
| `/clear` | Clear the selected Cof-Ai conversation display, or the initial display when no session is selected. This is not secure deletion and does not clear provider history, staged data or terminal scrollback. |
| `/requests`, `/request ID` | List outstanding requests or review one in the selected session. Long reviews open at the beginning; use Page Down to read the rest. Reviewing terminal input shows escaped bytes in session scrollback; the initial notification omits the content. |
| `/providers` | List discovered and explicitly registered providers. |
| `/doctor` | Check the local workspace, selected transport, backend and provider files, provider-home settings, and a known Kiro profile-lookup issue. Does not start providers or verify login or model access. |
| `/provider add [--replace] NAME "ABSOLUTE-PATH" acp [ARGS...]` | Register an ACP executable and its direct startup arguments; changing an existing registration requires `--replace`. |
| `/provider add [--replace] NAME "ABSOLUTE-PATH" codex\|claude` | Register a Codex app-server or Claude executable; changing an existing registration requires `--replace`. |
| `/provider home NAME`, `/provider home NAME "DIRECTORY"`, `/provider home NAME --default` | Inspect, set or clear the directory passed to new provider processes. |
| `/provider remove NAME` | Remove an explicit registration, leaving executable files and live sessions alone. |
| `/workspace`, `/workspace "PATH"` | Show the full current project path, or switch projects after closing all live sessions. |
| `/save-session [--replace]`, `/sessions`, `/resume [NAME] [--terminal\|--terminal-input] [--role ROLE] [--trust-workspace]`, `/forget-session NAME` | `/resume` lists open and saved sessions; `/resume NAME` selects an open session or restores its saved provider ID. Completed resumable provider turns automatically save the reference, without enabling plaintext transcript logging. `/save-session` also enables local logging; inspect notices for write results. Replacing a different saved conversation requires `--replace`. Resume displays saved local history without resending it and can opt into ACP callbacks or stage a role. Claude resume requires the trust flag. Forgetting leaves provider history intact. |
| `/models`, `/model MODEL` | List up to five pages of Codex models or an available ACP/Claude model snapshot; select a model for the next Codex turn, request an advertised ACP model change, or request a Claude model change. |
| `/approve ID CHOICE`, `/cancel-approval ID` | Respond to an outstanding permission request in the selected session. |
| `/choose ID NUMBER` | Select a numbered option from the selected session's pending ACP permission request; the exact provider-offered ID is used. Review the request first. |
| `/answer ID QUESTION_ID TEXT`, `/send-answers ID` | Stage answers to a supported Codex input request, then send them. |
| `/share SOURCE`, `/share-live SOURCE`, `/share-review`, `/send-share`, `/discard-share` | Stage a completed response or frozen, labeled in-progress snapshot for the selected target; select that target to review, send or discard it. Only one share can be staged at a time. |
| `/cancel` | Request cancellation of the selected active turn. |
| `/quit`, `/exit` | Close the hub; cleanup attempts remaining owned resources even if an earlier close or log operation fails. |

Paths and other arguments containing spaces can be quoted. The hub starts providers only after an explicit session command and does not automatically share a conversation between them. The user reported successful Codex and Kiro turns in a normal Windows profile; live permissions, restoration and sharing remain unverified. See [provider compatibility](provider-compatibility.md) and the [user guide](user-guide.md) for supported protocols and limitations.

Enter `/caffie` (alias `/coffi`) for guided setup with the Caffie template preselected and session name `Caffie`. Choose a provider, review or edit the instructions, enter `/setup create`, choose a model or `/setup default`, then type your goal. `/caffie PROVIDER` skips provider selection. No saved workspace role is required or overwritten. `/setup start` sends the reviewed instructions alone if you want an introduction first; `/setup cancel` discards the draft but leaves an already created session open. If a session named Caffie exists, select it or choose another name using `/setup provider PROVIDER NAME`. Caffie is a customizable provider-backed team guide and agent doctor; the template grants no permissions and does not automatically share other sessions. These commands belong inside Cof-Ai, not PowerShell.

Sending a prompt, applying reviewed role instructions, or sending reviewed shared context returns that conversation to the bottom and follows incoming output. Scrolling up pauses following so you can read earlier messages; End returns to live output. A rejected submission does not reset your reading position.

`/verify-report PATH` inspects a startup report with the Rust backend without launching a provider. To produce one in a normal terminal, run `python scripts\probe-kiro-startup.py --engine v1 --report kiro-startup.json` from the project root. The report path must be new. The probe starts Kiro and may create a provider session, but sends no model prompt. Its report excludes raw diagnostics, paths and session IDs. Imported reports are not authenticated evidence: startup success does not verify model access, permissions, or tools. Inspection reads at most 8192 bytes and Rust rejects unsupported fields and step combinations.

`/verify` explains the reviewed startup-check handoff. `/verify start` opens a separate review console on Windows, inheriting the CLI's permissions without elevation. It does not queue, approve or retry a check. `/verify host` displays a PowerShell launch command as a manual alternative. `/verify request kiro-startup` or `/verify request codex-startup` queues a fixed check; `/verify list` shows bounded request IDs/states and `/verify status ID` reads full details. Listing never executes or retries requests; invalid evidence and partial listings are labeled. The host requires an explicit `RUN ID` or `DENY ID` decision in its own terminal. Requests contain no arbitrary command or model prompt, and claimed requests are not automatically retried. See `/manual provider-verification` for scope and trust requirements. Native Windows wheels include this helper and the fixed probe scripts. Installed requests use the selected workspace; probe code comes from shipped application resources.

Session names may contain printable Unicode and spaces, up to 80 characters; quote a name containing spaces when using it as an argument. Names in `/agent select`, `/share`, and `/share-live` are matched without regard to letter case. The share preview identifies the actual source and destination before anything is sent. Cof-Ai command permissions remain scoped to each session regardless of its display name.

If a command permission change cannot be confirmed, Cof-Ai stops that session because the policy may have changed. A definite rejected change leaves its previous policy in place.

Enter `/agent new` to list direct-start choices, or `/New Agent` to begin guided setup at provider selection. Neither starts a session until you choose to create one; detection does not verify login or compatibility.

When the workspace path is too long for the header, `...` marks its shortened beginning so the project end stays visible. Use `/workspace` to see the full path.

Options that take a value require it immediately after the option: for example, `/agent new kiro --role scout --terminal`. A missing or empty role or model value is rejected before starting or resuming a session; a following flag cannot stand in for that value.

Pending request commands accept either the full provider ID or the short handle shown beside it, such as `@1`. Handles are scoped to their selected session and specific request, and are never reused during a hub run. The `@` followed by digits syntax is reserved for handles; if a provider uses an ID in that form, use the displayed handle.

For terminal input, `ask` requires a separate decision for each write, `automatic` permits writes without per-write review, and `user-only` denies agent writes. Pipe acceptance does not prove that the child consumed the bytes. The pipe is not a pseudoterminal and does not support terminal resizing or full-screen programs. The opt-in path has local protocol-fixture coverage but has not yet been verified with installed Kiro.


## Agent tools and loops

`/tool add TOOL TARGET_AGENT MAX_CALLS "INSTRUCTIONS"` registers a helper; `/tool grant PARENT TOOL` explicitly permits delegation. `/tool revoke PARENT TOOL`, `/tool list`, `/tool show TOOL`, and `/tool remove TOOL` manage live bindings. API parents use granted tools directly. New ACP parents can use `/agent new PROVIDER NAME --tools TOOL1,TOOL2`; other MCP-capable CLI parents use `/tool bridge PARENT` and their native MCP settings. `/tool reset PARENT` explicitly resets the bridge workflow budget.

`/tool call TOOL "INPUT"` calls once. `/workflow run TOOL LIMIT "INPUT" [DONE_MARKER]` repeats until the response's final nonempty line equals the marker (default `DONE`), the limit is reached, or a failure occurs. `/workflow stop` prevents later calls without claiming to cancel remote work; `/workflow status` shows current status. See [agent tools, limits and examples](agent-tools.md).

## API workflows

`/api` shows configuration and request controls. `/api setup freeai [KEY_ENV_NAME]` installs example chat, image, video, speech and translation workflows without making a request. `/new agent freeai NAME` and `/caffie freeai` then use the regular guided setup. `/api add NAME HTTPS_ENDPOINT KEY_ENV_NAME chat|json [MODEL]` registers another bearer-authenticated JSON API. `/api list`, `/api show NAME` and `/api remove NAME` inspect/manage settings.

`/api run NAME PAYLOAD.json` stages an exact request for review; `/api review` redisplays it, `/api send` authorizes it and potential charges, `/api discard` drops the draft, and `/api result` redisplays the last returned result. API outputs are never automatically sent to agents. See [API setup and examples](api-workflows.md) for key setup, billing, supported response formats and limits.

## Copying output

`/copy` copies the selected session retained display to the Windows clipboard, or the local setup display when no session is selected. `/copy reply` copies the latest assistant response, including a current partial response. No prompt is sent. Copied review or conversation text may contain private details. Clipboard errors are reported; mouse selection depends on the terminal host.

## Creative application helpers

/app list discovers local apps; /app new blender NAME creates a native Blender helper; /app schema blender shows its scene format; /app task REQUEST.json submits structured input to the selected helper. Creation requires explicit review. See [creative application tools](creative-apps.md) for delegation, limits and CapCut status.


## Interactive request review and reply formatting

Press Tab to review the first pending request for the selected session, or use /request @N for a specific request. Up/Down selects an offered choice; Enter sends the selection. No default is selected. Escape returns without answering. Page Up/Down and the wheel scroll full details. The composer draft is preserved. Switching sessions or withdrawing/replacing the request invalidates the panel.

Structured questions offer their supplied answers plus Other for typed text. After all questions, review the answers and explicitly select Send. Permission requests offer only provider-supported decisions; custom text cannot authorize an operation. Ordinary prose questions remain ordinary conversation replies.

Colored display accents Markdown headings, emphasis, inline code, quotes and fenced code while retaining source punctuation, indentation and line wrapping. Copy, logs and provider text retain the original content. Plain/no-color mode remains available. This is lightweight formatting, not a full Markdown renderer.


Native ArtCraft helpers use `/app new APP NAME`. Supported app identifiers are `designcraft`, `photocraft`, `solidcraft`, `filmcraft`, `vectorcraft`, `pdfcraft`, `soundcraft`, `wordcraft`, `gridcraft`, `deckcraft`, `figcraft`, `lightcraft`, `cadcraft`, `effectcraft`, `materialcraft` and `texturecraft`. `/app tools` lists the selected helper's supported tools; `/app describe TOOL` shows its schema; `/app audit` shows its live Rust decision log. `/app schema APP` explains that adapter's limits and structured input; `/app task FILE` submits a task for review. Support differs by app: a supported helper does not expose every native operation. See [native creative tools](creative-apps.md#connected-artcraft-helpers) for model delegation and verification.


## YouTube channel workflow

/youtube setup shows Google Desktop OAuth prerequisites. /youtube new NAME creates the Rust-backed helper; /youtube doctor checks local encryption; /youtube connect CLIENT.json opens Google consent. /youtube status shows channel identity, /youtube jobs shows upload recovery records, and /youtube disconnect removes the local grant. Native tools use /app tools, /app describe TOOL and /app task FILE.json with the existing explicit review panel. Uploads are private; publish is separate. See [YouTube manual](youtube.md) for setup, permissions and unverified live-account checks.


## Custom role/class verification

Create a saved class with `/role create builder engineer`, customize it with `/role set builder instructions "YOUR INSTRUCTIONS"`, then start an agent with `/agent new PROVIDER NAME --role builder`. Wait for each role operation to finish. Review the staged instructions and use `/role apply` to send them. A role's recommended command mode does not change permissions.

Editing a saved role does not rewrite an already-staged review snapshot. Use `/role discard` and `/role prepare builder` to review the updated version. `/resume NAME --role builder` restores the saved provider conversation and stages the current saved role for explicit application. It does not automatically send the role. If local display/logging fails after role submission, Cof-Ai records that submission and clears the draft; do not resend automatically. A rejection before submission leaves the draft available for review and retry when ready.

Developer check: `python scripts/verify-codex-role-loopback.py --rust-provider-service .tools/cofai-rust-target/release/cofai-provider-service.exe --select-rust-in-cli` tests customization, target isolation, class edits, reviewed snapshots and restore using installed Codex and a local model simulator. It does not verify a real model's adherence to the role.

## Caffie's remembered provider

`/caffie tools` connects the **selected ready session** to registered agent tools and live native app helpers, and displays its tool guide. Caffie's guided setup does this automatically for API/ACP providers. Other CLI providers need manual MCP connection; see [Caffie's connected tools](agent-tools.md#caffies-connected-tools). Refresh grants access but does not execute tools or approve actions. Use it again after adding helpers; use `/tool revoke PARENT TOOL` to narrow access.

After Caffie's guided setup accepts the first task, Cof-Ai remembers the provider for future launches. /caffie (or /coffi) selects an existing Caffie session; otherwise it reuses the saved installed provider and opens instruction review. /caffie PROVIDER overrides that choice. /caffie forget clears it. Missing/unavailable preferences fall back to choosing a provider. No provider is started and no context is sent merely by reusing this preference.

Only the provider name is stored in the per-user hub/caffie-v1.json file. Model selection, credentials and conversation history are not included. To restore the actual conversation, use `/resume Caffie`. Completed resumable turns now remember the provider reference automatically; `/save-session` remains available to save earlier and enable local logs.

### Continuing sessions

In the Cof-Ai prompt, `/resume` lists choices and `/resume "AGENT NAME"` continues the chosen conversation. An already-open session is selected without sending a prompt or starting another process. A disconnected session must first be closed with `/agent close NAME`, then restored with `/resume NAME`. Startup flags cannot modify an already-open session.

Closing the agent currently being configured also cancels its guided setup, so a new setup can begin immediately. Closing a different agent leaves the active guided setup intact; no staged context is sent by closing either session.

After the first completed turn, supported provider sessions save their name, provider and opaque history ID in the workspace-scoped session store. They never overwrite a different saved conversation with the same name. An error is displayed if saving fails; retry with `/save-session` (or explicitly replace with `--replace`). `/forget-session NAME` prevents that same live identity from being automatically saved again in this hub. API chat and native helpers have no remote conversation restoration; unconfirmed Claude IDs are not saved. Actual restoration depends on provider history still being available. This cannot recover sessions already closed before their IDs were saved.

## Image questions


Finish guided agent setup before `/image`: choose the model, then send the reviewed context with the first text task or `/setup start`. `/setup cancel` explicitly abandons the remaining setup. Image commands cannot bypass the pending context/model steps for that session.

Use `/image --list [DIRECTORY]` to find exported PNG/JPEG files locally (default: selected session's workspace). Quote paths with spaces. Rust checks one directory, skips links and subdirectories, and returns relative paths with header metadata or attachment rejection reasons. The listing stops at 50 image candidates or 1000 directory entries and labels partial results; it is not an exhaustive search. Filename extensions select candidates; file bytes determine their format. Browsing works in busy or text-only sessions after setup and does not send images to a provider. Pick a listed path explicitly for inspection or sending.

Use `/image --inspect "preview.png"` to check a workspace image locally before sending it. Rust reports format, dimensions, byte count and resolved path without returning embedded image bytes or calling a model. Select a session to establish the workspace; inspection also works for busy or text-only sessions after guided setup. The same PNG/JPEG, size and workspace restrictions apply. This is a header check, not pixel decoding or visual quality verification. A useful creative loop is: export a preview with the app helper, inspect it locally, send `/image "preview.png" Review this against my brief`, then review proposed edits through the app's normal approval flow. Comparing a reference and result uses the command below. Nothing is attached automatically.

Select a Codex or image-capable ACP agent, then enter `/image "relative/path.png" Describe this image` in Cof-Ai. This sends the image and question to the selected provider/account. Use quotes for paths with spaces. The path must resolve inside that session's workspace. ACP providers must advertise image input. Codex uses the app-server image input format. In either case, the selected model must support vision. Unsupported sessions fail before sending.

Image input accepts PNG and baseline/progressive JPEG, up to 400 KiB and 4096×4096. Export a smaller PNG or JPEG preview from PhotoCraft for larger work. For example: `/image "photo.jpg" Describe the composition and suggest edits`. Format is detected from file bytes, not the extension. Rust packages the file and checks its header; this is not a full image decode or visual verification. Build with `scripts/build-rust-backend.ps1` if `cofai-image.exe` is missing. Local transcript logs keep the question and image reference, not embedded image bytes. Local history alone cannot reconstruct the attachment; provider history behavior depends on the provider. This command does not automatically attach exports or share images with other agents. Codex receives the packaged bytes as an image data URL; its command/adapter mapping and real tmux delivery to a local protocol fixture are tested (`python scripts/verify-tmux-startup.py --codex-images`). Real Codex data-URL acceptance and authenticated vision remain unverified. Claude and API chat attachment support is not included yet.



### Compare a reference and exported result

In the selected ready Codex or image-capable ACP session:

```text
/image --compare "reference.png" "result.png" -- Compare image 2 against image 1 and suggest specific edits.
```

Use two to four workspace PNG/JPEG paths followed by `--` and a question. Images arrive in path order; refer to image 1, image 2, and so on. Rust validates every image before the single prompt is sent. The entire batch must fit within 400 KiB; each image is limited to 4096 pixels per dimension. Invalid or out-of-workspace inputs reject the whole batch. Export small previews from the creative helper first. No automatic image sharing or editing occurs: send a separate editing task through the connected helper and review its requested actions. Export again to compare the next result.

The same selected-model vision limitation and header-only validation described above apply. Comparison routing has automated adapter coverage; authenticated model interpretation is not yet verified. Transcript references preserve input order but do not store attachment bytes.
