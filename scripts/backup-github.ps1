[CmdletBinding()]
param([switch]$Run, [string]$AuthorName, [string]$AuthorEmail)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
# Trust only this user-selected project for these commands; no global exception.
$gitProjectOptions = @('-c', ('safe.directory=' + $projectRoot.Replace('\', '/')))
$remoteUrl = 'https://github.com/aislinnmccubbins806-del/Co-Fi.git'
if (-not $Run) {
    Write-Host "Back up $projectRoot to $remoteUrl"
    Write-Host 'Run with -Run to commit nonignored files and push. Existing remote history is preserved.'
    Write-Host 'If GitHub already has branches, a separate cofai-backup-* branch is uploaded.'
    exit 0
}

function Invoke-GitChecked {
    param([string[]]$GitArguments)
    & git @gitProjectOptions @GitArguments
    if ($LASTEXITCODE -ne 0) { throw "Git failed: $($GitArguments[0]). No automatic retry was attempted." }
}

Push-Location $projectRoot
try {
    if (-not (Test-Path -LiteralPath '.git')) {
        Invoke-GitChecked -GitArguments @('init', '-b', 'main')
    }
    $remoteNames = @(& git @gitProjectOptions remote)
    if ($LASTEXITCODE -ne 0) { throw 'Cannot inspect Git remotes.' }
    if ($remoteNames -notcontains 'origin') {
        Invoke-GitChecked -GitArguments @('remote', 'add', 'origin', $remoteUrl)
    } else {
        $existingRemote = & git @gitProjectOptions remote get-url origin
        if ($LASTEXITCODE -ne 0) { throw 'Cannot inspect origin.' }
        if ($existingRemote -ne $remoteUrl -and $existingRemote -ne ($remoteUrl -replace '\.git$', '')) {
            throw 'Origin points elsewhere. Review git remote -v before continuing.'
        }
    }
    # Check connectivity/authentication before creating the backup commit.
    $remoteHeads = @(& git @gitProjectOptions ls-remote --heads origin)
    if ($LASTEXITCODE -ne 0) { throw 'Cannot read GitHub repository. Complete Git authentication, then rerun.' }

    if (-not $AuthorName) { $AuthorName = & git @gitProjectOptions config user.name }
    if (-not $AuthorEmail) { $AuthorEmail = & git @gitProjectOptions config user.email }
    if (-not $AuthorName) { $AuthorName = Read-Host 'Commit author name' }
    if (-not $AuthorEmail) { $AuthorEmail = Read-Host 'Commit author email (GitHub noreply email is supported)' }
    if ([string]::IsNullOrWhiteSpace($AuthorName) -or [string]::IsNullOrWhiteSpace($AuthorEmail)) {
        throw 'Commit author name and email are required.'
    }
    Invoke-GitChecked -GitArguments @('config', '--local', 'user.name', $AuthorName)
    Invoke-GitChecked -GitArguments @('config', '--local', 'user.email', $AuthorEmail)

    Invoke-GitChecked -GitArguments @('add', '--all')
    # Refuse accidental runtime/credential files even if somebody previously forced them into Git.
    $tracked = @(& git @gitProjectOptions ls-files)
    if ($LASTEXITCODE -ne 0) { throw 'Cannot inspect staged files.' }
    $unsafe = @($tracked | Where-Object {
        $_ -match '(^|/)(\.tools|\.cofai|\.venv|target|__pycache__)/' -or
        $_ -match '(^|/)\.env($|\.(?!example$))' -or
        $_ -match '(^|/)(client_secret[^/]*\.json|youtube-client[^/]*\.json|account\.bin)$'
    })
    if ($unsafe.Count) { throw "Runtime or credential files are tracked; review before uploading: $($unsafe -join ', ')" }
    $oversized = @($tracked | Where-Object { (Get-Item -LiteralPath $_).Length -ge 100MB })
    if ($oversized.Count) { throw "Files exceed GitHub's file limit: $($oversized -join ', ')" }
    & git @gitProjectOptions diff --cached --quiet
    $diffExit = $LASTEXITCODE
    if ($diffExit -eq 1) {
        Invoke-GitChecked -GitArguments @('commit', '-m', 'Back up Cof-Ai project progress')
    } elseif ($diffExit -ne 0) { throw 'Cannot inspect staged changes.' }
    Invoke-GitChecked -GitArguments @('rev-parse', '--verify', 'HEAD')

    $destination = 'main'
    if ($remoteHeads.Count) { $destination = 'cofai-backup-' + (Get-Date -Format 'yyyyMMdd-HHmmss') }
    Invoke-GitChecked -GitArguments @('push', 'origin', "HEAD:refs/heads/$destination")
    $localCommit = & git @gitProjectOptions rev-parse HEAD
    $remoteCommit = @(& git @gitProjectOptions ls-remote origin "refs/heads/$destination")
    if ($LASTEXITCODE -ne 0 -or $remoteCommit.Count -ne 1 -or
        ($remoteCommit[0] -split '\s+')[0] -ne $localCommit) {
        throw 'Push returned, but remote commit verification failed. Inspect GitHub before retrying.'
    }
    Write-Host "Verified GitHub backup: $localCommit"
    Write-Host "https://github.com/aislinnmccubbins806-del/Co-Fi/tree/$destination"
} finally { Pop-Location }
