# tmux installer retry cache

The workspace-local installer now caches each successfully downloaded package after verifying its pinned SHA-256. On retry it verifies the cached file again before reuse. Invalid cached files are left untouched and stop the installer, and concurrent attempts do not overwrite a cache entry. This preserves a successful tmux download if the later libevent download fails.

Local PowerShell fixtures exercised a failed dependency download, retry without downloading tmux again, a tampered cache file, and a simulated successful installation. A real attempt from the restricted environment still failed to connect to both MSYS2 servers; no tmux executable was installed or session tested. The user was asked to retry the updated installer from their normal PowerShell.

## November 3 retry

The project-local tmux executable was still absent. A fresh installer attempt in the restricted environment failed to connect to both configured MSYS2 sources for tmux; it did not start a session. The normal-profile retry and a real attach/control test remain outstanding.

