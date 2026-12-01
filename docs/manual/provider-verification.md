# Live provider verification

Use `/manual provider-verification` inside Cof-Ai to read this guide. Local fixtures, native application tests and installed-wheel checks do not establish authenticated provider behavior. User-supplied live turns are separate evidence; permissions, restoration, cancellation, tool use and model vision need checks matching those exact capabilities. The roadmap records current release checks.

## Startup

### Open the review console directly

On Windows, `/verify start` opens the Rust review host in a separate console without copying a PowerShell command. It uses the current CLI's permissions; it does not elevate or remove sandbox restrictions. A second invocation for the same queue root will not launch another host while its previous process remains running. In installed builds, switching workspaces can open a separate host for the new workspace; existing hosts continue reviewing their own queues. A process launch is not proof of host readiness or provider startup.

The command does not queue, approve or retry checks. Review each request in the new console using its exact `RUN ID` or `DENY ID` instruction. Use `/verify list` and `/verify status ID` in Cof-Ai to read results. The console runs independently of the CLI; close it when finished. `/verify host` remains the manual launch alternative. A claimed request without a result remains unresolved and is not replayed.

### Reviewed normal-terminal handoff

When Cof-Ai or its development agent cannot use your normal Windows profile, Cof-Ai can queue a fixed startup check for a host you launch yourself. Rust owns the queue, validation, one-time claiming, execution and report handling. This does not change the requesting process's permissions. It is not an unattended privileged command runner.

For a source build, build the helper once from the checkout with `cargo build --release --locked --offline -j 1 --manifest-path agent-cli/rust-command-core/Cargo.toml --bin cofai-verification-host`, using the project's `.tools/cofai-rust-target` Cargo target directory. Then inside Cof-Ai:

```text
/verify host
/verify request kiro-startup
/verify list
/verify status REQUEST_ID
```

`/verify host` displays the exact PowerShell launch command; it does not launch another process for you. Run that command in normal PowerShell and leave it open. It executes application-supplied probe code and your configured provider executable, so only launch it for an application installation and provider configuration you trust. The host displays each fixed check for review. Type `RUN REQUEST_ID` to execute or `DENY REQUEST_ID` to reject. Queueing a request or reading status never executes a probe. `codex-startup` is the other supported check; arbitrary programs, arguments, model prompts, native app actions and publication are not accepted.

In a source checkout, requests and results live under the checkout's `.tools/verification-handoff`. In an installed build, they live under the selected workspace's `.tools/verification-handoff`. The host launch command selects the same root. Installed probes come from the application's resources, not a workspace `scripts` directory; Python isolated mode ignores `PYTHONPATH` and user-site imports. The queue cannot supply a probe path. A claimed request is never automatically retried; if the host is interrupted, inspect the result rather than treating silence as success. Shared files are unauthenticated local evidence. A startup pass does not prove model access, tools or permissions. Use `/verify-report PATH` for the existing report inspection flow.

`/verify list` displays local request IDs, check names and states without starting a host or running a check. It reads at most 1000 directory entries and displays up to 50 request entries, explicitly labeling partial listings. Malformed or unreadable request evidence is shown as `invalid`; other entries remain discoverable. An absent queue produces an empty listing without creating directories. Use `/verify status ID` for full details. A stored `started` marker does not prove a worker is currently alive.

Status rejects contradictory records, state transitions without a claim, and completion without a matching passing startup report. These consistency checks still do not authenticate shared files. The host stops explicitly if its queue contains more than 1000 entries, instead of silently overlooking later requests. Stop hosts before manually archiving reviewed terminal requests outside that queue; do not remove active/unknown claims to make them run again. The helper never automatically deletes or replays requests.

Native Windows wheels include the verification host and both fixed startup probes; source builds must build the host as described above. `/verify-report` remains available independently. It removes manual copying of probe commands/results but does not create a CapCut project, connect a Google account or verify visual quality. Those need their own reviewed operations.

Open PowerShell in a project directory and run `cof-ai` (or run `.\cof-ai.cmd` from the Cof-Ai repository). Enter `/providers` to see the detected executables. Start each provider explicitly:

```text
/agent new codex codex-check
/agent new kiro kiro-check
/agent new claude claude-check --trust-workspace
```

Only start Claude in a trusted project: its headless mode skips its own workspace trust dialog, so Cof-Ai requires the explicit flag. Use Left and Right to select each session. Record whether each changes from `starting` to `ready`, `error`, or `disconnected`, and any displayed error. Claude's ready status means initialization succeeded; its session ID is confirmed only during a turn. A missing executable or an authentication error is a failed or incomplete check, not a passing integration test. `/quit` exits without sending a prompt.

## Short turns and routing

The user has reported simultaneous ready Kiro and Codex sessions with separate sent/completed entries in `/inbox` after a short turn in each, and demonstrated switching from Codex to Kiro using the left arrow. Live cross-session sharing remains unverified.

An isolated ACP fixture has also been driven through the Windows terminal to review and explicitly deny a permission request, save and resume a session, and display restored history without automatically sending a new prompt. This covers the local interface and fixture protocol, not live Kiro or Codex approval and restoration behavior.

Provider registration was also exercised through the terminal using an isolated ACP fixture: adding it, starting a session, and removing the registration left the running session usable. Compatibility with an arbitrary third-party CLI still depends on that provider's ACP implementation.

An interactive Windows pseudo-terminal test using the isolated fixture also exercised direct `/run` under `user-only`: a user-entered command displayed its output and exit code, `/run-cancel` produced an observed cancelled outcome for a running command, and a subsequent user command completed. The explicit test invoked `cmd.exe`; Cof-Ai passed it as an argument and did not insert a shell itself. This was not a tmux or installed-provider callback check.

The `bash scripts/cof-ai-tmux.sh [session-name]` launcher starts Cof-Ai through Git Bash and `winpty`; `bash scripts/cof-ai-tmux.sh --attach [session-name]` attaches. The project-local runtime uses `.tools/cofai-tmux/sockets/cofai.sock`, addressed relatively to avoid long-path socket failures. The current working directory becomes the Cof-Ai workspace. On November 4, actual tmux 3.8 checks covered startup, a second attached client, two isolated ACP fixtures, arrow switching, resizing, explicit denial, wrong-session rejection and shutdown. The normal launcher also passed startup and exit in a fresh deep temporary project. Repeat that check with `python scripts\verify-tmux-startup.py`. No authenticated provider was used. The older observations below describe the path to this verification.

On Windows, `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-tmux-local.ps1` attempts a workspace-local installation of pinned tmux and libevent files from MSYS2, checking the published SHA-256 hashes before extraction. It retries transient failures and falls back from MSYS2's redirector to its primary server. Verified downloads are cached under `.tools/cofai-tmux/cache` and rechecked before reuse, so a later retry can keep a successful download if another package fails. A cache file with the wrong hash is left untouched and installation stops. It needs network access and Git for Windows; it does not modify the system PATH. After installation, it requests a detached Cof-Ai session. A normal-profile attempt downloaded tmux but timed out on libevent; fallback, cache reuse, tampering rejection and a simulated successful install have fixture coverage. Those installation failures preceded the successful November 4 tmux startup checks described above. See the [official tmux package](https://packages.msys2.org/packages/tmux) and [libevent package](https://packages.msys2.org/packages/libevent?variant=x86_64) for their published details.

On November 3, a retry from the restricted development environment could not connect to either MSYS2 download source. The user subsequently downloaded the packages in a normal profile, enabling the November 4 checks above. The installer was repaired to extract split libevent runtime DLLs and reuse existing matching files. A November 4 Kiro v1 probe still failed before initialization with `home directory not found` and an unavailable Windows profile lookup; it sent no model prompt. Live Kiro testing requires a usable provider profile.

If the sessions are ready and you choose to use a small amount of provider usage, select `codex-check` and enter `Reply with the single word CODEX.` Select `kiro-check` and enter `Reply with the single word KIRO.` For Claude, select `claude-check` and enter `Reply with the single word CLAUDE.` Verify that each response appears in the selected session, that `/inbox` reports the turns separately, and that responses do not appear in other conversations. A completion event indicates that the turn ended; inspect the response separately.

## Models

For each ready session, select it and enter `/models`. Record the displayed IDs, whether the list is a startup or settings snapshot, and any unsupported or error notice. If an ACP provider advertises a model selector and you choose to test a change, use `/model MODEL_ID` with an offered value, wait for the provider confirmation, and check `/models` again. A request or an unconfirmed result does not establish that the change took effect. Codex's `/model` selects the requested model for its next turn, where the provider validates it. If the provider exposes no model selector, record that limitation rather than inventing a model ID.

## Save and resume

For each ready session, select it and use `/save-session`. Claude requires a provider-confirmed session ID before saving. Close the session with `/agent close`, then use `/sessions` and `/resume codex-check`, `/resume kiro-check` or `/resume claude-check --trust-workspace` as applicable. Verify the provider restores the selected conversation, that prior messages are identified as history where supported, and that no new prompt is sent automatically. Claude's displayed history comes from its export control when supported; its `ready` status alone confirms only the initialization handshake, so a restore check also needs a subsequent turn that confirms the prior context. ACP restoration depends on the provider advertising session loading; an unsupported load is a limitation, not a pass. Use `/forget-session NAME` to remove the local saved entry afterwards if desired; this does not delete provider history.

An ACP session may explicitly opt back into experimental terminal callbacks with `/resume NAME --terminal`. Its Cof-Ai command policy starts at `ask` again; it does not inherit the prior live session's policy. `/resume NAME --role ROLE` stages role instructions for review but does not send them. A local ACP fixture checked both options and the no-automatic-prompt behavior; installed-provider behavior remains unverified.

## Approvals, cancellation and errors

If a provider naturally presents a permission request, `/requests` lists its session and ID and `/request ID` shows the selected session's request. Respond only with the intended offered choice. An approval path is unverified if no request was exercised. `/cancel` requests cancellation of an active turn; check for the provider's actual stop or completion event rather than treating the request itself as proof of cancellation. Record unsupported callbacks or disconnects as limitations to investigate.

For a useful report, note the provider, the command or step, and the visible status or error. Avoid including credentials, private prompts, provider session IDs, or unrelated project contents.
## Repeatable terminal image check

Run `python scripts/verify-tmux-startup.py --api --images` from the project folder after building the Rust backend and installing the local tmux runtime. It drives the real terminal with an isolated ACP fixture, checks exact PNG bytes and text arriving at that fixture, and checks that an unavailable image sends no prompt. It also exercises guided setup, API request preview, a bounded helper call and shutdown. It uses no model account or external API requests. A passing result verifies terminal/protocol plumbing, not model vision. The November 10 combined run passed and removed its temporary project.

## Terminal layout and review checks

`python scripts/verify-tmux-startup.py --layout` checks the live CLI at 80×24, 40×24, 40×12 and 110×30. Add `--plain` to set `COFAI_PLAIN=1` and `NO_COLOR=1` and check that captured terminal output contains no SGR styling. The layout exercise opens the activity trail and returns to the selected conversation, then presents a local fixture permission request at 40×12: its final detail must be reachable by paging, Enter without a selection must send nothing, and selecting denial must deliver exactly one denial. The fixture performs no native action and uses no account. These checks do not establish every font's width behavior or theme contrast.


## Rapid terminal input check

Run `python scripts/verify-tmux-startup.py --rust-provider --input-burst` from the repository. It sends a 665-character prompt with quotes and punctuation to a local ACP fixture, checks the exact user text separately from Caffie's intentional tool-guide prefix, and verifies one delivery. It also queues a new setup command immediately after closing another agent, without waiting for close acknowledgement. No model account is used.

Combine `--input-burst --layout --plain` to exercise plain terminal output and four sizes in the same run. `--installed-python PATH/TO/python.exe` tests an existing wheel installation. Both normal and plain installed runs passed on November 10. Measured burst time included shell/tmux harness overhead; it is not a typing-latency benchmark. These checks did not reproduce the earlier partial-command observation and do not prove all terminal/clipboard input paths lossless.

## Codex startup-only report

From the project folder in normal PowerShell, run:

```powershell
python scripts/probe-codex-startup.py --report codex-startup-check.json
```

Use `--provider NAME` for a registered Codex-protocol alias. `/doctor` supplies the matching command when Windows profile lookup is unavailable. The probe uses the selected configured executable and existing home override, waits at most 15 seconds per handshake step (`--timeout 5..120`), and never sends a model prompt. It records process start, initialization, thread creation and cleanup, without raw provider diagnostics or thread IDs. Existing report files are not overwritten; use a new filename for another observation. A startup failure does not justify changing permissions or automatically retrying unknown remote work.

Inside Cof-Ai, use `/verify-report codex-startup-check.json`. The report remains unauthenticated imported evidence; even all startup steps passing does not verify model access, image interpretation, tools or permission behavior. Profile lookup can be available, unavailable, unsupported or unknown. The current restricted-environment observation starts Codex but loses the connection before initialization; normal-profile verification remains needed.

## Historical verification notes

### Early tmux observations (superseded)

The requested tmux-driven verification is still open. No tmux or WSL installation was found in the restricted development environment. Git Bash's `winpty` bridge launched the Windows hub and accepted `/providers`; the hub now enables virtual-terminal output where supported to avoid visible escape characters on that bridge. This does not establish that a tmux setup can run or control the hub. The environment could not reach the official MSYS2 package server for a local installation.

Inside the session, the launcher now selects the project virtual environment when present and falls back to `python` on PATH. An argument-inspection fixture checks both selections, including paths containing spaces; it does not test `winpty` or tmux with the new selection.

The updated inner launcher was subsequently exercised with real Git Bash and `winpty` in a Windows pseudo-terminal. It opened the hub, displayed the full selected workspace path containing spaces through `/workspace`, and exited cleanly. This bypassed tmux, so starting, attaching to and controlling a tmux session remain unverified.

These entries describe the state when recorded. Older statements about missing tmux support, suite counts or unfinished fixes are superseded by later evidence; they are retained for traceability, not as current instructions.

Latest November 10 evidence: the [full quality check](../../journal/experiments/2026-11-10-full-quality-check.md) ran 605 Python tests with five skips and passed 115 Rust tests with one ignored profile-dependent check. Separate Blender, local YouTube and installed OpenCode checks subsequently passed. OpenCode now has a [real save/close/resume check](../../journal/experiments/2026-11-10-opencode-resume.md) preserving an empty session ID without model prompts. Authenticated history replay, model/tool access and normal-profile credential verification remain open. Older chronological counts below are historical.

Latest November 4 local regression: 505 CLI tests passed with one unavailable directory-symlink skip. Rust command, provider-service and pixel-art integration and isolated installed-OpenCode startup were enabled; startup sends no model prompt. All eight custom-game tests also passed. These results include the guided Caffie flow and shutdown-failure isolation, and supersede older suite counts below. Real tmux guided setup has separate local ACP fixture evidence; authenticated callbacks and clean-machine verification remain open.

November 4 normal-profile Kiro evidence: the user supplied successful report-enabled v1 initialization and session creation, then a live Python-transport session answered `COFAI-CHECK-OK` and completed its turn. `/save-session` acknowledged saving `verification-check`. This verifies the observed turn and save acknowledgement, not restoration, tools, cancellation or the Rust provider transport. The startup report was separately imported through the hub's Rust validator.

After adding a versioned result for versioned terminal-input proposals, the complete offline Rust suite and 469 Python CLI tests passed, with one Python skip. Both Rust backends, the pixel-art adapter and isolated installed-OpenCode startup were enabled in the Python run; no model prompt was sent by the startup checks. Installed Kiro input and tmux remain unverified.

After versioning the private terminal-input proposal, the full offline Rust suite and 467 Python CLI tests passed, with one Python skip. Both Rust backends, the pixel-art adapter and isolated installed-OpenCode startup were enabled for the Python run; no model prompt was sent by the startup checks. Installed Kiro input and tmux remain unverified.

A local ACP fixture through the real Rust provider service checked completion ordering with the manager's event consumer deliberately paused on the final update. The session stayed busy until the update was released, then emitted that update before completion. All 14 Rust bridge tests passed. This does not verify an authenticated provider.

A Windows pseudo-terminal check selected the experimental Rust provider transport and started two local ACP fixtures. At 40 columns both sent a permission request using the same provider ID; the header showed two pending requests, `/requests` showed distinct handles and owners, and a cross-session denial was rejected. Explicit denial in each owning session completed both fixture turns. No authenticated model or tmux was used.

After the request-reminder and identifier display changes, the full CLI regression passed 462 tests with one skip. Both local Rust backends, the pixel-art adapter and isolated installed-OpenCode startup were enabled; the startup checks sent no model prompt. This is not authenticated-provider or tmux verification.

After the provider-registration and composer changes, the full CLI regression passed 459 tests with one skip. Both local Rust backends, the pixel-art adapter and isolated installed-OpenCode startup were enabled; the startup checks sent no model prompt. This is not authenticated-provider or tmux verification.

The Rust provider service now exits with an error after malformed, incomplete, missing-ID or oversized frontend frames; clean EOF remains a normal shutdown. A Windows fixture also verified that malformed input stopped a running provider's delayed-write child. Local framing tests, all nine provider-service tests and 13 Python bridge tests passed; the bridge tests used the rebuilt release service. Input-read errors use the same cleanup path but were not separately induced.

After the Rust provider-service backpressure changes, the full offline Rust suite passed, followed by 456 Python CLI tests with one skip. Both Rust backends, the pixel-art adapter and isolated installed-OpenCode startup were enabled for the Python run; no model prompt was sent by the startup tests. This is not authenticated-provider or tmux verification.

The experimental Rust provider service now bounds shutdown after it receives a close request or reaches input EOF. It also exits nonzero if its output queue remains full for two seconds or its output pipe breaks, including when saturation happens before a close can be read. Queued messages may be lost and pending outcomes are uncertain. Local process tests covered these cases, normal close and Windows descendant cleanup. Twelve bridge tests and a Codex/OpenCode local-simulator routing check passed against the rebuilt service. This does not cover every output-backpressure race or establish authenticated-provider behavior.

An additional Windows process fixture verified that output saturation also stopped a provider's delayed-write descendant. Separately, a bridge fixture forcibly terminated the service during a pending request and observed a transport error, disconnect event and rejection of later work. Thirteen bridge tests and seven Rust provider-service tests passed; the bridge fixture did not itself reproduce output saturation.

After the delayed-expansion launcher fix, the full CLI regression again passed 455 tests with one skip, with both Rust backends, pixel-art integration and isolated installed-OpenCode startup enabled. No model prompt was sent by the OpenCode startup checks. A fresh project-local tmux installer attempt failed to connect to either MSYS2 package source; no tmux session was tested.

A fresh Kiro v1 startup probe in the restricted development environment still failed before initialization: Windows profile-folder lookup returned unavailable and Kiro reported that it could not find the home directory. No model prompt was sent. The user's earlier normal-profile Kiro turn remains separate evidence; live permission and restoration checks remain open.

The Rust backend's offline test suite also passed after correcting an audit-test filter that confused command and input IDs from separate namespaces. The tests cover local process, permission, input, transport and renderer fixtures; they do not establish authenticated provider or tmux behavior.

After the Windows launcher update, a November 3 regression ran 455 Python tests with both Rust backends, the pixel-art adapter and isolated installed-OpenCode startup enabled: no failures and one skip. The initial run exposed a launcher test fixture importing the real package through `PYTHONPATH`; the fixture was isolated and the complete suite rerun. This does not establish authenticated-provider or real tmux behavior.

After the activity-occurrence identity change, a full November 3 regression ran 453 Python tests with both Rust backends, the pixel-art adapter and isolated installed-OpenCode startup enabled: no failures and one skip. This does not establish authenticated-provider or real tmux behavior.

After the activity-trail status anchoring change, a full November 3 regression ran 452 Python tests with both Rust backends, the pixel-art adapter and isolated installed-OpenCode startup enabled: no failures and one skip. This does not establish authenticated-provider or real tmux behavior.

After the activity-trail update, a full November 3 regression ran 451 Python tests with both Rust backends, the pixel-art adapter and isolated installed-OpenCode startup enabled: no failures and one skip. This does not establish authenticated-provider or real tmux behavior.

After conversation and activity-trail resize anchoring, a full November 3 regression ran 450 Python tests with both Rust backends, the pixel-art adapter and isolated installed-OpenCode startup enabled: no failures and one skip. This does not establish authenticated-provider or real tmux behavior.

After the scroll-anchoring changes, a full November 3 regression ran 447 Python tests with both Rust backends, the pixel-art adapter and isolated installed-OpenCode startup enabled: no failures and one skip. This does not verify terminal resizing, authenticated providers or a real tmux session.

After the response and history newline fixes, a full November 3 regression ran 442 Python tests with the Rust integrations, pixel-art adapter and isolated installed-OpenCode startup enabled: no failures and one skip. These checks do not establish authenticated-provider behavior or a real tmux session.

After the recent launcher, workspace, setup-check and session-boundary changes, a November 3 local regression ran 438 Python tests with both Rust backends, the pixel-art adapter and isolated installed-OpenCode startup enabled: no failures and one skip. The full Rust suite also passed offline. These results do not establish authenticated provider behavior or a real tmux session.

The provider-cancelled terminal-create integration fixture subsequently passed 20 separate-process repetitions with the real Rust command backend. The earlier intermittent Windows workspace cleanup failure did not recur; its cause remains unknown.

On November 3, a subsequent `scripts\test-all.cmd` run completed the 430-test Python suite twice with no failures. The real Rust command, provider-service and pixel-art integration tests were enabled; both runs skipped the unavailable directory-symlink test and two installed OpenCode tests because their executable was not configured for this run. This does not replace the isolated OpenCode startup run described below or establish the cause of the intermittent workspace cleanup failure.

After that run, the two skipped installed OpenCode startup tests passed separately with the workspace-local executable and isolated profiles; they sent no model prompts. The installed OpenCode loopback also passed session separation, reviewed sharing, frozen live sharing, concurrent permission decisions, denial, cancellation and resume checks through both provider transports. The Rust transport was selected with `/transport` in that run. The loopback used a local model simulator, not an authenticated service.

The updated Windows launcher also opened the real hub in a pseudo-terminal with the normal environment and with an empty PATH, using the project virtual environment. Basic help and inbox navigation, rejection of a malformed role option, and clean exit were observed; no provider was started. This did not use tmux or verify a clean-machine installation.

An additional Windows pseudo-terminal check changed the actual console from 80×24 to 40×20 and back with `mode.com`. Both resize commands returned success, and Cof-Ai redrew its layout after each size change without keyboard input. This did not use tmux or establish that scrollback stays anchored through a resize.

A subsequent pseudo-terminal check preloaded a scrolled local conversation and repeated both resizes. The same marked text remained visible at each size without input. This did not use a provider or tmux and did not test activity-trail anchoring.

An earlier local regression on November 3, 2026 ran 418 Python tests with both Rust backends, isolated OpenCode startup and the Rust pixel-art adapter enabled: no failures and one skipped directory-symlink test. An earlier run exposed a stale Kiro test double that failed at setup; the double was updated to match transport selection, and the suite was rerun. A separate ACP integration run intermittently failed to remove a temporary workspace because Windows reported it in use; a rerun and eight focused repeats passed, but the cause remains unverified. The full Rust suite also passed after the command identity change. A separate Windows junction test confirmed that a junction pointing outside the workspace is rejected; it does not replace the skipped symlink case. OpenCode startup sent no model prompt. These checks do not replace the live checks below.

To compare local transport overhead without using a provider account, build the Rust service and run `python scripts\benchmark-provider-transport.py --rust-provider-service .tools\cofai-rust-target\release\cofai-provider-service.exe`. It measures sequential request/reply round trips, with and without one event, against the same temporary local fixture. It also measures up to eight simultaneous requests within one session, checking a unique token in every response; `--inflight` selects 1–32 workers. A separate case measures concurrent independent sessions with one event per call; `--sessions` selects 1–8 sessions. It reports medians, 95th percentiles and concurrent throughput after warmup. Results include fixture and bridge processing but exclude startup, real models and network latency; the transports also have different buffering and failure behavior. They are not a prediction of end-to-end model speed.

In one 100-sample local run with up to eight in-flight requests in a single session, Python measured a 0.412 ms median and the experimental Rust bridge 0.929 ms; each reply matched its request token. This is a single synthetic workload, not a general speed comparison or a measurement of model response time.

The benchmark also checks ordered event bursts before each response; `--burst-events` selects 1–100 events. In one 100-sample run with 16 events of 256 bytes, median burst time was 3.542 ms for Python and 6.951 ms for the experimental Rust bridge. This is a local fixture measurement, not evidence of real-model latency or a general performance ranking.

After buffering the Python-side provider stdout reader, a subsequent 100-sample run on the same machine measured 0.424 ms for Python and 2.484 ms for the Rust bridge in that burst case. Both paths use the buffered reader, and the Rust bridge retains confirmed event acknowledgements. Runs were separate and local; workload and system variation limit the comparison. Partial UTF-8, multiple frames, size limits and shutdown with inherited stdout have targeted coverage. Installed Codex and OpenCode loopbacks passed after the change; these used simulated models.

The local protocol fixtures do not establish that the installed Codex, Kiro or Claude CLI works with the hub and a particular account. The checks below are for a normal Windows terminal where the CLIs you want to test already work. Starting a provider may create a provider-owned session. The optional turn checks send one short prompt to each provider and may use account credits.

An additional local ACP fixture exercised two simultaneous command requests using the same provider request ID. The hub rejected an approval from the wrong selected session; an explicit denial prevented one command and an explicit approval ran the other. This passed with both provider transports and the Windows Rust command backend. It does not establish installed-provider behavior.

Another local ACP fixture replaced a requested executable after its approval was presented. The Rust runner refused to start it; Cof-Ai reported a definite start failure to the fixture, retained the session, and handled a later request. Unknown outcomes still fail the affected session rather than being described as a definite start failure. Installed-provider behavior for this scenario remains unverified.

If startup reports that a home directory cannot be found, `/provider home NAME` explains the directory expected by that provider. Set an existing directory using `/provider home NAME "DIRECTORY"` and start a new session; choose the provider's existing configuration if you intend to use its current login. An isolated Codex startup reached ready with an explicitly selected configuration directory. In this restricted environment, Kiro still failed to find its operating-system home even with a `KIRO_HOME` override; the override is not guaranteed to fix every Windows profile restriction.

If Kiro disconnects without an explanation, run `python scripts\probe-kiro-startup.py` from the project directory in a normal PowerShell window. The probe uses Cof-Ai's Kiro provider configuration and attempts initialization and session creation without sending a model prompt; it may create a provider-owned session. It waits up to 60 seconds per step, reports the failing step and available diagnostics, and shows the names of provider requests without answering them. On Windows it also reports whether the operating system's profile-folder lookup succeeded, without printing the returned path. A failed lookup may contribute to startup failure but does not prove Kiro uses that lookup. For an automatically detected Kiro, `--engine v1`, `--engine v2`, or `--engine v3` selects an engine for that probe only. Review the output for private information before sharing it. The displayed exit code is after probe cleanup and can reflect the probe stopping the process.

On November 2, the normal-profile Kiro probe without an explicit engine completed ACP initialization but did not receive a session-creation response within 60 seconds. A second probe explicitly using v1 created a session successfully. Cof-Ai now selects v1 for automatically detected Kiro, and the user reported a successful hub turn. Live permissions and restoration still need verification.

After installing OpenCode, run `python scripts\probe-opencode-startup.py` from the project directory to check ACP initialization and session creation without sending a model prompt. It uses Cof-Ai's detected or explicitly registered `opencode` provider and any configured provider-home override; startup may create a provider-owned session and use its normal network access. Review diagnostics before sharing them. Passing this probe does not verify a model turn or permissions.

To repeat the isolated two-session OpenCode startup tests, set `COFAI_OPENCODE_TEST` to the full path of the native executable and `PYTHONPATH` to `agent-cli\src`, then run `python -m unittest discover -s agent-cli\tests -p test_opencode_installed.py -q`. These use temporary profile directories and send no model prompts. OpenCode 2.2.5 passed after startup coordination was added; authenticated turns, permissions and restoration are still open.

For an optional Claude protocol smoke test without a model-service account, run `python scripts\verify-claude-loopback.py` from the repository. It starts the installed Claude executable with a temporary profile and dummy key, directs model requests to a loopback simulator, and exercises a streamed turn, explicit allow-once/deny decisions against a temporary file, resuming prior conversation context without automatically sending a prompt, and cancellation of a slow stream. Supply `--claude-executable "C:\path\to\claude.exe"` if it is installed elsewhere. This is not an authenticated service test and is separate from the normal test suite.

For the installed Codex executable, `python scripts\verify-codex-loopback.py` checks a streamed turn, resume history, and restored context against a local simulator without automatically sending a prompt on resume. Add `--check-models` to query the model list and verify that a selected model reaches the next simulated request. Add `--check-cancel` to interrupt a slow simulated turn and verify a subsequent turn. Separately, `--check-permission` simulates a temporary tool request and explicitly rejects or cancels it using a choice the provider offers; the script checks that the temporary file was not written. `--check-error` verifies that a simulated service failure is reported as an error rather than a completed turn. Run the cancellation, permission, and error scenarios separately. Use `--codex-executable "C:\path\to\codex.exe"` if needed. These use a temporary configuration and dummy key, not your authenticated service, and are separate from the normal test suite.

On November 3, those four scenarios passed again against the installed Codex executable through each provider transport. In the permission scenario Codex offered cancellation, and the temporary write did not occur. The reviewed-role loopback also passed through both transports; no authenticated model service was contacted.

`python scripts\verify-codex-role-loopback.py` uses two installed Codex sessions, a temporary workspace and a local model simulator to check customized role creation, review, explicit delivery and session isolation. It confirms the exact reviewed message reaches only the intended session and that an `automatic` role recommendation does not change either session's `ask` command policy. It needs the Windows Rust backend built and accepts `--codex-executable` and `--rust-provider-service`; it passed through both transports. It does not test an authenticated service or whether a real model follows the instructions.

In a Windows pseudo-terminal, the local ACP fixture and real Rust role backend were also used to create an engineer role, edit its mission, start a session with `/New Agent ... --role`, review and explicitly apply it, deny the fixture's review request, and inspect the role and `ask` permission status. The test workspace was removed afterward. This was a fixture, not a real model or tmux session.

A separate pseudo-terminal run with two local ACP fixture sessions exercised mixed-case source selection, rejection of discard from the wrong session, review from the destination and explicit share submission. The fixture workspace was removed afterward; this was not an authenticated-provider or tmux test.

Another pseudo-terminal run used two installed OpenCode sessions through the Rust provider transport, an isolated profile and a local model simulator. Both turns completed, Left selected the other session, the activity trail showed the turns, and a reviewed share was explicitly submitted. The simulator observed separate initial prompts and the shared response in the intended follow-up. Temporary files were removed. No authenticated service or tmux session was used.

A subsequent pseudo-terminal check combined installed Codex and OpenCode sessions through the Rust provider transport, each connected to its own local model simulator. Their initial prompts remained separate; a Codex response was reviewed and explicitly shared to OpenCode. Left-arrow switching and the activity trail were also exercised. Both profiles and the test harness were removed. No authenticated service or tmux session was used.

To repeat the mixed-provider routing check without an interactive terminal, run `python scripts\verify-codex-opencode-loopback.py`. Add `--rust-provider-service .tools\cofai-rust-target\release\cofai-provider-service.exe` to select the experimental Rust transport, or provide executable paths with `--codex-executable` and `--opencode-executable`. The script uses disposable profiles, dummy credentials and local simulators. It checks the initial prompts remain separate, briefly observes that staging alone sends no request, explicitly sends reviewed responses in both directions, and checks that each source receives no new turn. It passed through both transports. It does not verify authenticated models, provider-owned tools or tmux.

Another Windows pseudo-terminal run used the ACP terminal-callback fixture and the real Rust command backend. After reviewing the exact command, a denial left its temporary marker absent; a later approval ran it, created the marker and returned output. The check exposed CRLF in agent output being displayed as `?`; live agent responses now normalize CRLF, including across chunks, while sanitizing an isolated carriage return. The approved path was repeated interactively with clean output. This did not use an installed provider or tmux.

The installed Codex role loopback was repeated after the session-save and submission-status changes using both the Python transport and `/transport rust` selection. Both runs received the reviewed role only in the intended session and retained `ask` for both sessions. The model service remained local and simulated.

`python scripts\verify-multiagent-loopback.py` starts both installed CLIs with isolated local simulators. It checks separate prompts and responses, then confirms a staged Codex response reaches Claude only after `/send-share`. Use `--codex-executable` and `--claude-executable` to specify native executable paths when discovery does not find them. This checks local routing, not authenticated services.

OpenCode has also been exercised locally with `python scripts\verify-opencode-loopback.py`: two installed OpenCode processes exchanged separate prompts with a local model simulator, and a reviewed response was sent to the other session only after confirmation. This is a local protocol and routing check, not a test of a paid or authenticated model.

Add `--check-parallel-permissions` to start two simulated temporary-write requests concurrently. The check verifies that the other session's handle cannot be used, explicitly allows one write and denies the other, and checks both files in the disposable workspace. It passed with the Python and experimental Rust provider transports. These are OpenCode's provider permissions, not Cof-Ai terminal callbacks, and the model service is simulated.

Adding `--check-cancel` holds a simulated model stream open, requests `/cancel`, checks that OpenCode reports a stopped turn, and checks that a subsequent turn completes. This passed with the default transport and with `--rust-provider-service PATH_TO_SERVICE`. It does not verify cancellation against an authenticated model or Kiro.

Adding `--check-live-share` holds a simulated response open while the user-facing hub stages `/share-live one`. It checks that the partial snapshot is labeled and stays unchanged after the source finishes, that no model request carries it before `/send-share`, and that the target receives the reviewed snapshot without the later text. This passed with the installed OpenCode executable through both the default and experimental Rust transports. It does not verify an authenticated model service.

Adding `--check-resume` checks OpenCode's advertised ACP loading capability. When supported, it saves and closes a session, restores the same session with labeled history, observes for an unsolicited model request, and then checks that a subsequent explicit turn completes with its prior context. OpenCode passed this local simulator check through both transports. If loading is not advertised, the script reports restoration as untested. Authenticated service behavior remains unverified.

Adding `--check-permission` configures the isolated OpenCode profile to ask for permission and makes the simulated model request a write to a temporary marker. The hub reviews the actual ACP request and explicitly selects an offered rejection (or cancels if none is offered); the script verifies the file does not appear. The installed executable passed with rejection through both transports. This does not establish behavior for every tool, policy, or authenticated service.

Adding `--check-terminal` opts the first OpenCode session into Cof-Ai terminal callbacks and asks its own permission for a harmless simulated `echo` tool call. In the observed run, OpenCode did not send an ACP terminal callback on either transport. The script reports the callback as unverified and exits with status 2; it does not claim that Cof-Ai's command policy governed the provider-owned tool.

The experimental Rust provider bridge has also been exercised with the installed Codex CLI and a local model simulator. Run `python scripts\verify-codex-loopback.py --rust-provider-service PATH_TO_SERVICE --check-permission` to verify an explicit cancel of a simulated tool request; run it separately with `--check-cancel` to verify restoration, interruption of a slow turn, and a subsequent turn. In the verified run, the cancellation prevented the temporary write and the interrupted turn reported stopped. These checks do not use an authenticated model service and do not establish all cancellation races.
