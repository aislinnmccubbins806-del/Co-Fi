# YouTube channel tools

Cof-Ai now has a Windows Rust YouTube service and a terminal helper for channel reads, local upload preparation, private uploads, explicit resume/status checks and separately reviewed publication. This implementation has local/protocol fixture coverage. **A real Google account connection, upload and publication have not been verified yet.** No video was sent to Google during development.

## Set up the Google client

Inside Cof-Ai, `/youtube setup` displays these steps:

1. Create/select a project in [Google Cloud Console](https://console.cloud.google.com/).
2. Enable **YouTube Data API v3** for that project.
3. Configure Google Auth Platform branding and audience. While testing, add your own Google account as a test user.
4. Create an OAuth client whose application type is **Desktop app**. Download the client JSON to a private local folder outside your repository. Do not paste its contents into a model prompt.
5. Create a helper and check the Windows credential store:

   ```text
   /youtube new channel
   /youtube doctor
   ```

6. After the doctor reports `ready_for_oauth: true`, connect:

   ```text
   /youtube connect "C:\Users\YOUR_NAME\private\youtube-client.json"
   ```

   Google sign-in opens in your system browser. Choose the intended account/Brand identity and review consent. Return to Cof-Ai and check `/youtube status` for the actual channel identity. A helper marked ready is not necessarily authenticated.

The implementation follows Google's [desktop OAuth flow](https://developers.google.com/identity/protocols/oauth2/native-app), using a random loopback callback port, state, PKCE-S256 and offline refresh authorization. It requests `youtube.force-ssl`, which supports the read/upload/update workflow. The Google grant is broader than Cof-Ai's exposed tools: Cof-Ai does not implement video deletion, comments, ratings, advertising or channel configuration. Google may require project/app verification and applies quota and account restrictions; check the current console status for your project.

## Prepare, upload, inspect, publish

With the YouTube helper selected:

```text
/app tools
/app describe prepare_upload
/app describe upload_private
/app describe publish
```

Tools accept `{"tool":"NAME","arguments":{...}}`. Submit that JSON directly, or put it in a file and use `/app task FILE.json`.

| Tool | What it does |
| --- | --- |
| `@list`, `@describe` | Cached catalogue/schema metadata; no native/API operation |
| `prepare_upload` | Hashes and validates a workspace file and metadata locally; no network |
| `channel` | Reads the authenticated channel's details and statistics |
| `videos` | Lists a page of the connected channel's uploaded videos; accepts optional `page_token` |
| `video` | Reads one owned video's metadata, privacy and processing state |
| `upload_private` | Creates a resumable upload with explicit private visibility and sends the reviewed file |
| `upload_status` | Queries a recorded resumable upload without sending video bytes |
| `resume_upload` | After new approval, queries server progress and sends only the remaining reviewed file bytes |
| `publish` | Makes an owned, processed, unscheduled private video public after a separate review |

Example local preparation:

```json
{
  "tool": "prepare_upload",
  "arguments": {
    "file": "C:\\absolute\\workspace\\exports\\video.mp4",
    "title": "My video",
    "description": "The description to show on YouTube.",
    "category_id": "22",
    "made_for_kids": false,
    "contains_synthetic_media": true,
    "tags": ["creative work"]
  }
}
```

The audience and synthetic-media declarations must accurately describe your video; the example values are not recommendations for every upload. Category IDs must be valid for YouTube. Change only `tool` to `upload_private` when ready to request the actual upload. It requires a connected channel and another review. Files must be absolute paths within the helper's fixed workspace, regular files without linked ancestors, in MP4/MOV/WebM/MKV format, from 1 byte through 2 GiB. Validation checks paths, size, hash and metadata limits; it does not decode or certify media content. The source is opened with write/delete sharing denied while reviewed and transmitted.

Press **Tab**, or `/request @N`, to review. Arrows select; Enter sends the explicit decision. Escape returns without answering. The review shows the channel, file identity and metadata. `upload_private` always sends `privacyStatus: private` and disables upload subscriber notifications. It never silently publishes. This explicit setting matters because the API's default privacy is not guaranteed to be private. See Google's [upload reference](https://developers.google.com/youtube/data/reference/rest/v3/videos/insert).

After upload, request `video` with the returned `video_id` and check processing. Publication is a separate request:

```json
{"tool":"publish","arguments":{"video_id":"VIDEO_ID_11"}}
```

Preparing this review reads the video's current metadata. Cof-Ai checks channel ownership, private visibility, processed upload state and absence of a schedule. The review shows title, description, channel, watch URL and private-to-public change. Execution reads the video again, rejects a changed revision, and sends `If-Match` with the update. It preserves the returned mutable status fields rather than replacing them with assumed defaults. A successful response must confirm public visibility. Google controls actual acceptance and availability; see [videos.update](https://developers.google.com/youtube/data/reference/rest/v3/videos/update).

## Let a model use the helper

```text
/tool add youtube_channel channel 20 "YouTube helper. Input is JSON with tool and arguments. Use @list and @describe. Prepare locally, upload privately, inspect processing, then request publish separately. All native actions require human review. Never retry an unknown outcome."
/tool grant PARENT youtube_channel
```

For a new ACP model session, use `/agent new opencode producer --tools youtube_channel`. Existing API parents can use `/tool grant` on their next turn. Existing CLI parents need their supported MCP setup through `/tool bridge PARENT`; grants alone do not configure an existing CLI. See [agent tools](agent-tools.md). Tool grants allow requests to reach the helper; they do not authorize upload or publication. Account connection/disconnection and credential access are not model tools. One account helper can be open at a time; its native connection owns an exclusive account-store lock.

## Recovery, storage and limits

- `/youtube jobs` lists saved upload job IDs and observed state without exposing resumable URLs. `/app audit` shows bounded live approval/outcome records. Upload records and the most recent publication intent survive restart in the encrypted account store.
- Upload transport uses 8 MiB chunks and Google's [resumable protocol](https://developers.google.com/youtube/data/guides/using_resumable_upload_protocol). There are no automatic network retries. Reuse of a consumed approval is rejected. An existing same-channel upload record for identical file content blocks a new upload request to prevent accidental duplicates, except an explicitly rejected initiation that sent no media. Known validation/auth/permission/conflict HTTP rejections require a new human-reviewed request; they are not retried automatically.
- After interruption, inspect `upload_status` before an explicit `resume_upload`. Resume re-hashes the local file, requires the same channel and unchanged content, then uses Google's acknowledged byte range. If no resumable URL was returned, a job may be stuck at initiation; inspect YouTube Studio instead of blindly creating another upload. A failed or timed-out publication remains unknown until observation confirms it; it is not automatically retried.
- Native calls are bounded by the service/client deadlines. Slow uploads can stop before completion and require explicit recovery. Cancel/close cannot undo bytes already sent or a remote visibility change. Invalid local requests do not grant permission. Network uncertainty may close the helper; `/agent close` then `/youtube new NAME` reopens the saved account state.
- Access tokens remain in Rust memory. The Desktop client, refresh token, upload-session URLs and recovery records are protected with Windows DPAPI for the current user in `%LOCALAPPDATA%\CofAi\youtube\account.bin`. Production refuses OAuth when encryption cannot round-trip. A local lock prevents concurrent writers. This is not a sandbox against other software running as that Windows user. `COFAI_YOUTUBE_HOME` is an advanced override used for isolated fixtures; do not point it at a shared repository.
- `/youtube disconnect` removes the local stored grant; it does **not** revoke Google's authorization. To revoke it at Google, use [Google account permissions](https://myaccount.google.com/permissions). Do not commit OAuth client files, account stores or credential backups.
- This version supports one channel identity, private uploads and explicit public publication. Thumbnails, scheduling, captions, detailed Analytics reports, deletion and arbitrary metadata editing are not implemented.

## Verification

From the project root:

```powershell
python scripts\verify-youtube-local.py
```

This runs no network requests, opens no browser, and needs no Google client. It creates isolated `.tools/youtube-local-*` evidence, checks actual Windows credential encryption, exercises approval/denial and prepares a clearly synthetic local file that is never uploaded. It exits nonzero if credential encryption is unavailable. The report is local evidence, not a provider-startup report for `/verify-report`.

Observed here: the real hub/service preparation and review flow passed. Ten Rust protocol tests passed using a fake HTTP peer and an explicitly test-only store, covering loopback PKCE exchange, single-use approval, private uploads, publication checks, interrupted transfer/status and explicit resume. The actual Windows DPAPI check failed in the restricted development session, so normal-user encryption verification is still required. Those fixtures do not prove live Google consent, network/API compatibility, account access, upload processing or publication. After setup, verify read-only channel identity first; use a short private test video only after reviewing its upload request. Public publication always requires its own decision.
