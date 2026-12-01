# Agent tools and bounded workflows

Cof-Ai can expose an existing agent as a named helper tool. Its registration fixes the target live session, task instructions and per-run call cap. Rust owns grants, dependency checks, budgets and target reservations; Python dispatches approved calls through the existing session manager. The helper keeps its own history and permissions. Only the explicit tool input and returned helper text are exchanged, not the parent's full transcript. Use a fresh helper session when prior helper history should not influence or be revealed by a task.

## Register and grant a helper

With ready sessions named `reviewer` and `boss`:

```text
/tool add review reviewer 1 "Review the supplied work. Return concrete findings and evidence."
/tool show review
/tool grant boss review
```

The cap `1` means at most one reserved attempt per run. Repeated calls are rejected, not silently cached or retried. The parent can reuse the result already in its conversation without another call. Use a larger cap (maximum 20) for a task that legitimately needs multiple calls. Tool names must start with a letter or underscore and contain only letters, digits and underscores, up to 64 characters.

For an existing API parent, grants install function-tool definitions for subsequent turns immediately. The model/API must support OpenAI-style function calling. Cof-Ai accepts exactly one named call with a string `input` per model round; it never interprets prose or shell text as a call. Malformed, unknown, parallel or duplicate calls fail without executing them. Each parent turn has at most 20 model rounds and begins a fresh policy run. A helper tool failure stops that turn rather than retrying or silently changing providers. No model-tool behavior is enabled by default.

`/tool revoke boss review` withdraws authorization even while the parent is busy. It prevents queued calls from starting and prevents pending results from being delivered to that parent; it cannot undo work already sent. `/tool list` lists registrations. Revoke grants before `/tool remove review`.

## CLI parents via MCP

New ACP sessions can receive the Rust MCP server through Cof-Ai itself:

```text
/agent new kiro lead --tools review
/agent new opencode lead2 --tools review
```

This passes a scoped stdio MCP configuration in ACP session creation, with grants bound before provider startup. It does not edit global provider configuration or send a prompt. Actual availability depends on the provider starting MCP servers and on the selected model using tools; startup alone is not proof of either. `--tools` can be combined with other direct-start options. It currently applies to ACP sessions; API parents use `/tool grant`.

For another already configured CLI with MCP support:

```text
/tool grant boss review
/tool bridge boss
```

The latter displays a private stdio MCP server configuration. Add it through that CLI's supported MCP settings, not in a prompt. Cof-Ai does not automatically edit Codex/Claude/global settings. Some clients require reconnecting to load MCP settings; for ACP choose the direct `--tools` startup path instead. Keep the owning Cof-Ai session alive: closing/recreating it invalidates its old identity and bridge token.

The bridge listens only on loopback, requires a random per-parent temporary token and lists only granted tools. It is not an operating-system sandbox against other code running as the same user. Do not share the displayed token. The Rust MCP proxy supports initialization, tool discovery and tool calls; it does not claim to remotely cancel models. Its protocol follows the [MCP lifecycle](https://modelcontextprotocol.io/specification/2025-06-18/basic/lifecycle), [stdio transport](https://modelcontextprotocol.io/specification/2025-06-18/basic/transports) and [tool schema](https://modelcontextprotocol.io/specification/2025-06-18/server/tools). ACP startup uses the [session setup contract](https://agentclientprotocol.com/protocol/v1/session-setup).

MCP calls share one workflow budget until you explicitly enter `/tool reset boss`. Reset is rejected during an active bridge call. API-parent budgets reset per submitted turn; user workflows reset per `/workflow run` or `/tool call`. Resetting does not undo charges or turn uncertain prior work into a successful result.

## Run once or loop until done

A direct user call works with any registered target:

```text
/tool call review "Review this implementation plan..."
```

For repeated improvement, register a separate helper task with a larger cap:

```text
/tool add refine engineer 5 "Improve the supplied plan. Report remaining issues honestly."
/workflow run refine 5 "Improve this implementation plan..." DONE
/workflow status
/workflow stop
```

The workflow sends the task initially, then supplies the task and previous helper result on each repeat. It stops when the final nonempty response line exactly equals the chosen marker (`DONE` by default), the call cap is reached, the user stops it, or an error occurs. A done marker means the agent declared completion, not independent verification. The loop does not retry failed/ambiguous work. A stop request prevents further iterations; an already dispatched helper may continue and incur charges. You can inspect the helper session and use its existing cancellation command where its provider supports cancellation.

Marker-based `/workflow run` accepts text-agent helpers only. Native structured helpers (such as Craft, Blender and YouTube) require exact JSON, so this command rejects them before dispatch rather than appending prose to their input. Use `/tool call TOOL "INPUT"` for a single native request, or delegate orchestration to a text agent with explicitly granted native tools.

If the system cannot allocate or start a workflow worker, no helper task starts. Cof-Ai attempts to release that workflow's temporary grant and preserves the startup error. `/workflow status` reports when grant cleanup could not be confirmed; closing Cof-Ai releases the local policy service. This does not revoke another agent's deliberately configured grants. Run cleanup and temporary-session cleanup are attempted independently. If temporary-session cleanup fails after a running workflow finishes, a separate warning follows its result in workflow activity and becomes the latest `/workflow status` message. The result remains visible, but cleanup is not claimed successful and no helper call is retried.

## Boundaries and limits

- Tools and grants are scoped to live sessions in the current hub, not persisted across restarts. Closing a target invalidates its bindings; reusing its display name never inherits authority.
- Closing a helper also refreshes its API parents' advertised functions when those parents are ready. A parent already processing a turn finishes with its existing request snapshot, but the removed helper cannot receive new work. Pending refreshes belong to the original session object and are discarded when that session is replaced, even if its name is reused.
- A target handles one outstanding tool call at a time. Direct prompts cannot interleave with that reservation. Self-calls and dependency cycles are rejected in Rust.
- Budgets count reservations, including a later rejected dispatch; failures do not refund them. Limits are per tool/run, not a currency budget. Model requests may consume account credits.
- Model helper waits are bounded to 120 seconds; native creative helpers allow 630 seconds for review and execution. See [creative application tools](creative-apps.md). A timeout does not prove that work stopped. The target stays reserved until a terminal outcome is observed or the session closes. Late results cannot enter an ended parent run.
- Inputs are limited to 16000 characters and 32 KiB UTF-8; task instructions to 16 KiB; returned helper text to 32000 characters and 64 KiB. Oversized/truncated output fails the call rather than being presented as a complete result. Large feedback may stop a later loop iteration at its input bound.
- Role/provider permissions remain intact. A tool grant does not approve a helper's file or command request, grant another provider access to the shell, or certify its answer.

## Caffie's connected tools

Caffie's guided template setup now exposes existing registered agent tools and live Blender, DesignCraft, PhotoCraft, SolidCraft and YouTube helper sessions. The review screen lists the current tools/helpers before creation. It does not open apps, connect accounts or call helpers. Native helpers without registrations receive a stable `caffie_app_...` function name and a 20-attempt per-run cap; existing registrations retain their limits. Other model sessions are exposed only if already registered as tools. Rust still enforces grants, limits, identity and cycle checks.

Create the desired helpers first, then `/caffie PROVIDER`. ACP sessions receive the MCP bridge at creation; API sessions receive function definitions before the first task. Other CLI providers, including Codex, still require their native MCP configuration using `/tool bridge Caffie`; a grant is not proof that their model can call it. ACP sessions created without tools also need bridge configuration or recreation when adding tools later. Installed-provider discovery remains a live verification step.

For an existing session, select it and run `/caffie tools`. This explicitly grants currently registered tools and live native helpers to that selected session, including previously revoked tools whose target sessions are still available. Targets in `disconnected` or `error` state are excluded even if registered earlier; a revoked helper can be granted again after recovery through a new explicit refresh or grant. Refresh does not itself revoke existing grants or cancel work already sent. It sends no prompt and displays the guide that accompanies the next message. For narrower access use `/tool grant` and `/tool revoke`. Newly added helpers are not silently granted: run the refresh again when desired. Restored sessions need a fresh connection; live authority is not saved with the provider preference.

During Caffie's initial guided setup, explicit revocation removes the pending startup grant. Helpers closed, removed or re-registered before the first task are not granted through stale setup entries. The conversation can still begin with the remaining helpers; a replacement registration requires a new explicit grant or refresh.

Each subsequent message includes current granted tool names, targets, statuses, limits and usage instructions. The context is recorded separately in the session log. Native Craft/YouTube tools teach `@list` and `@describe` discovery before schema-based calls; Blender points to its declarative scene schema. Human action review, provider permissions and YouTube's separate publishing approval remain unchanged. Account setup is user-controlled. Detected-only applications are not advertised as callable. Other agents' transcripts and credentials are not included.

Caffie's guide also supplies exact resume commands and concrete helper setup examples, including `/app new photocraft image` (creates a helper session, not a document). An ACP session started with no helpers is described as having no Cof-Ai bridge attached, with instructions to create helpers before a new Caffie session for automatic attachment. The delegated-tool snapshot does not describe all provider-native capabilities, and a user instruction not to use tools is not evidence that tools are absent.

## Verification details

Local integration tests exercised a real Rust policy backend, a function-calling API parent with a simulated service, an existing helper session, queued revocation/expiry, and a real Rust MCP stdio-to-loopback-to-helper round trip. ACP subprocess startup received scoped MCP settings without a prompt. Actual tmux ran a bounded helper workflow and stopped at the explicit marker after one call. Authenticated model compliance and installed-provider MCP discovery still require live verification.
## Local logging failures after submission

A target still in guided setup cannot receive delegated helper work. Finish its context/model/first-task flow or explicitly cancel setup before calling it as a tool. Changing the selected recipient does not bypass this check.

If Cof-Ai reports `Helper task submitted; local logging/display failed`, the helper may already be working. Do not resend the task. Cof-Ai keeps its reservation until completion or failure is observed and continues waiting for the response. A local log failure does not turn an accepted dispatch into a rejected send; missing transcript entries are still possible. If response initialization itself failed, the result is not delivered as verified output.

