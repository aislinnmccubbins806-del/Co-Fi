# GitHub backup

From the project folder in your normal PowerShell:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\backup-github.ps1 -Run
```

The script targets `https://github.com/aislinnmccubbins806-del/Co-Fi.git`. It asks for a commit author name and email when they are not already configured. These are public commit metadata, not login credentials. Use your GitHub noreply email if you prefer. Complete any authentication through Git's account sign-in flow; never put passwords or tokens into chat, the repository, or the remote URL.

The script commits nonignored files and pushes without force. An empty remote receives `main`; a remote that already contains branches receives a separate `cofai-backup-TIMESTAMP` branch, preserving existing history. It checks that the remote commit matches the local commit before reporting success. It does not merge branches or change the repository's visibility.

If Codex initialized `.git`, its owner can differ from your Windows account. Each Git invocation trusts this exact project using command-scoped `safe.directory`. This does not add a global exception, trust other repositories, change ownership, or grant filesystem permissions.

Run without `-Run` to display the plan. The execution-policy option applies only to that PowerShell process; it does not change the machine's saved execution policy.

Local sessions, tools, virtual environments, build outputs and known credential files are excluded by `.gitignore`. The script also rejects tracked runtime/credential paths and files at least 100 MiB. These checks are not a comprehensive secret scanner: review new content before future backups. Do not force-add ignored files.

If connectivity or authentication fails, no upload is verified. If the final remote check fails after a push, inspect GitHub before retrying. The script never resets existing commits or automatically retries a failed push.
