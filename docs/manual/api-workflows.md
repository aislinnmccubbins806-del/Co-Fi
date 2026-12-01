# API chat and workflow setup

Cof-Ai can host text-only JSON API chat sessions and explicitly reviewed JSON POST workflows. Rust owns HTTPS, bearer headers, timeouts and response limits. Python presents setup, preview and results. No curl commands or model-generated shell code are executed by the API transport. Explicitly granted helper agents retain their separately configured provider permissions.

## Free.ai setup

Free.ai documents the endpoints used by the presets at https://free.ai/api/. Model availability and billing depend on the service/account. Presets are examples, not a live model catalog or a guarantee of free access. No paid fallback is selected automatically.

In your normal PowerShell, set the key without putting its value into command history:

```powershell
$env:FREE_AI_API_KEY = ([System.Management.Automation.PSCredential]::new('unused', (Read-Host 'Free.ai API key' -AsSecureString))).GetNetworkCredential().Password
cof-ai
```

Inside Cof-Ai:

```text
/api setup freeai
/new agent freeai helper
```

Continue the existing guided context/template review, `/setup create`, model selection and first-task flow. `/caffie freeai` selects Caffie's instructions. The configured `qwen7b` is an example from Free.ai's docs; `/setup model ID` can choose another exact ID. API readiness checks local configuration only, not credentials, model access or balance. Each submitted chat message authorizes sending this session's retained API conversation to its configured endpoint and may incur charges. Conversation histories remain separate across sessions.

API chat is buffered rather than streamed and supports completed text-only OpenAI-style responses. Model tool calls are disabled by default; explicitly granted [agent tools](agent-tools.md) can be used by a compatible function-calling model. Arbitrary model tools, remote session restoration and remote cancellation remain unsupported. `/save-session` rejects unsupported API restoration; `/copy` can copy the retained display. Closing a session cannot undo a request or billing. History is bounded; reaching its limit asks for a new session rather than silently dropping context.

## Image, speech, translation and video workflows

`/api setup freeai` registers `freeai-image`, `freeai-video`, `freeai-tts` and `freeai-translate` alongside chat. It stores only endpoints, kind, default model and credential-variable name in per-user Cof-Ai settings. Existing settings are not overwritten. For an alternate credential variable, use `/api setup freeai MY_KEY_VARIABLE` before these names exist.

Create a JSON payload file, for example `image-request.json`:

```json
{"prompt":"A sunset over mountains","model":"sdxl"}
```

Then inside Cof-Ai:

```text
/api run freeai-image image-request.json
/api send
/api result
```

`/api run` only freezes and displays the exact JSON payload, endpoint and credential-variable name. `/api send` explicitly authorizes that frozen request, including any costs; `/api discard` removes the draft. Later edits to the file or registry cannot alter the staged request. A default model from the preset is inserted only if the JSON omits it. Video has no default premium model: supply the model and other fields yourself and review them before sending.

Other example payloads:

```json
{"text":"Hello world","voice":"default","model":"kokoro"}
```

```json
{"text":"Hello world","target":"es"}
```

The result is bounded JSON, including service-returned image/audio/video URLs or job IDs. Cof-Ai does not automatically download, open, play or poll those results. HTTP success does not establish that an asynchronous generation job completed. `/api result` redisplays the last workflow result even if its originating session closed; it never sends that result to a model automatically.

## Custom API workflows

```text
/api add translator https://example.com/v1/translate MY_SERVICE_KEY json
/api add writer https://example.com/v1/chat/completions MY_SERVICE_KEY chat MODEL_ID
/api list
/api show translator
/api remove translator
```

Use real endpoints and an environment variable name containing the key, never the key value itself. Chat requires the completed OpenAI-style `choices[0].message.content`, assistant role and `finish_reason: stop` response. Generic JSON workflows support any object payload and JSON response with bearer authentication. Other authentication schemes, streaming, binary uploads, automatic job polling and arbitrary OpenAPI discovery are not implemented.

Settings are global to the local Cof-Ai user; payload paths resolve against the selected workspace. The key is read by the Rust child only at request time and is not stored in the settings, prompt, preview or log by this integration. Environment variables are not a credential vault: other processes launched from the same shell may inherit them. Restart Cof-Ai after changing the shell key. Configure only endpoints you intend to receive the key and payload.

Production requests require HTTPS and disable redirects, cookies, automatic authentication and connection retries. URL credentials/query strings/fragments are rejected. The backend limits payloads to 256 KiB, responses to 512 KiB and configured deadlines to 120 seconds. Workflow previews use a stricter 16000-byte input-file limit and display results up to 32000 characters with an explicit truncation marker. Remote errors do not expose their raw body; responses echoing the credential are withheld. Failed/ambiguous requests are not automatically retried.

## Verification

Local tests cover actual native WinHTTP request delivery, redirect blocking, timeout and size limits, Rust RPC validation, explicit frozen workflow sends, isolated conversation history and local guided startup with the real Rust service. These tests do not verify an authenticated Free.ai account. No user key was supplied to development tests and no live Free.ai generation was requested.
