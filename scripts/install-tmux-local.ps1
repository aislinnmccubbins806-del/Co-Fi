# Install pinned, hash-checked MSYS2 tmux files beside this project.
# Does not change the system installation or PATH.
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$destination = Join-Path $root '.tools\cofai-tmux'
$gitBash = Join-Path $env:ProgramFiles 'Git\bin\bash.exe'
if (-not (Test-Path -LiteralPath $gitBash -PathType Leaf)) {
    throw 'Git Bash was not found in Program Files. Install Git for Windows or adapt this installer.'
}
if (-not (Get-Command curl.exe -ErrorAction SilentlyContinue) -or -not (Get-Command tar.exe -ErrorAction SilentlyContinue)) {
    throw 'curl.exe and tar.exe are required.'
}
$packages = @(
    @{
        Name = 'tmux 3.8-1'
        Url = 'https://mirror.msys2.org/msys/x86_64/tmux-3.8-1-x86_64.pkg.tar.zst'
        Sha256 = '8ccd83d29f0f29aa5ed283f00c4770e55731a0f36e488ed05d7a5226034c2560'
        Member = 'usr/bin/tmux.exe'
        Relative = 'usr\bin\tmux.exe'
    },
    @{
        Name = 'libevent 2.1.13-1'
        Url = 'https://mirror.msys2.org/msys/x86_64/libevent-2.1.13-1-x86_64.pkg.tar.zst'
        Sha256 = 'ce967e0bbeb4cf396a42e6cd7516b6bbcef23237bf0a55099adbdfe1e9b3fce3'
        Member = 'usr/bin/msys-event-2-1-7.dll'
        Relative = 'usr\bin\msys-event-2-1-7.dll'
    }
)
foreach ($component in @('core', 'extra', 'pthreads')) {
    $dependency = $packages[1].Clone()
    $dependency.Name = "libevent $component 2.1.13-1"
    $dependency.Member = "usr/bin/msys-event_$component-2-1-7.dll"
    $dependency.Relative = "usr\bin\msys-event_$component-2-1-7.dll"
    $packages += $dependency
}
New-Item -ItemType Directory -Path $destination -Force | Out-Null
$cache = Join-Path $destination 'cache'
New-Item -ItemType Directory -Path $cache -Force | Out-Null
$stage = Join-Path $destination ('staging-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $stage | Out-Null
$downloaded = @()
$archives = @()
$installed = @()
try {
    foreach ($package in $packages) {
        $cached = Join-Path $cache ($package.Sha256 + '.pkg.tar.zst')
        if (Test-Path -LiteralPath $cached) {
            $item = Get-Item -LiteralPath $cached -Force
            if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $item.Length -gt 4000000) {
                throw "Invalid cached package for $($package.Name); it has not been overwritten: $cached"
            }
            $actual = (Get-FileHash -LiteralPath $cached -Algorithm SHA256).Hash.ToLowerInvariant()
            if ($actual -ne $package.Sha256) { throw "SHA-256 verification failed for cached $($package.Name); it has not been overwritten: $cached" }
            Write-Host "Using verified cached $($package.Name)."
            $archives += $cached
            continue
        }
        $archive = Join-Path $stage ('download-' + [guid]::NewGuid().ToString('N') + '.pkg.tar.zst')
        $downloaded += $archive
        # The geo-redirector can select an unreachable mirror. Try it and the
        # official primary server; each result still requires the pinned hash.
        $sources = @($package.Url, $package.Url.Replace('https://mirror.msys2.org/', 'https://repo.msys2.org/'))
        $downloadSucceeded = $false
        foreach ($source in $sources) {
            Write-Host "Downloading $($package.Name) from $source ..."
            & curl.exe --fail --location --silent --show-error --connect-timeout 8 --max-time 45 --retry 1 --retry-delay 1 --max-filesize 4000000 --output $archive $source
            if ($LASTEXITCODE -eq 0) { $downloadSucceeded = $true; break }
            Write-Warning "Download failed for $($package.Name); trying another source if available."
        }
        if (-not $downloadSucceeded) { throw "Download failed for $($package.Name) from both MSYS2 sources." }
        $actual = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($actual -ne $package.Sha256) { throw "SHA-256 verification failed for $($package.Name)." }
        # Never replace a file another process may have placed in the cache.
        # If a concurrent installer won the race, fail and let a later run
        # re-check the existing file rather than trusting its contents.
        [IO.File]::Move($archive, $cached)
        $archives += $cached
    }
    for ($index = 0; $index -lt $packages.Count; $index++) {
        $package = $packages[$index]
        & tar.exe -xf $archives[$index] -C $stage $package.Member
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath (Join-Path $stage $package.Relative) -PathType Leaf)) {
            throw "Could not extract $($package.Name)."
        }
    }
    New-Item -ItemType Directory -Path (Join-Path $destination 'usr\bin') -Force | Out-Null
    foreach ($package in $packages) {
        $target = Join-Path $destination $package.Relative
        if (Test-Path -LiteralPath $target) {
            $existing = Get-Item -LiteralPath $target -Force
            if ($existing.PSIsContainer -or ($existing.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
                (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash -ne
                (Get-FileHash -LiteralPath (Join-Path $stage $package.Relative) -Algorithm SHA256).Hash) {
                throw "Existing tmux file differs from the verified package; not overwritten: $target"
            }
            continue
        }
        Move-Item -LiteralPath (Join-Path $stage $package.Relative) -Destination $target -ErrorAction Stop
        $installed += $target
    }
} catch {
    foreach ($target in $installed) {
        if (Test-Path -LiteralPath $target -PathType Leaf) { [IO.File]::Delete($target) }
    }
    throw
} finally {
    foreach ($archive in $downloaded) {
        if (Test-Path -LiteralPath $archive -PathType Leaf) { [IO.File]::Delete($archive) }
    }
    foreach ($package in $packages) {
        $stagedFile = Join-Path $stage $package.Relative
        if (Test-Path -LiteralPath $stagedFile -PathType Leaf) { [IO.File]::Delete($stagedFile) }
    }
    foreach ($directory in @((Join-Path $stage 'usr\bin'), (Join-Path $stage 'usr'), $stage)) {
        if (Test-Path -LiteralPath $directory -PathType Container) { [IO.Directory]::Delete($directory) }
    }
}
Write-Host "Installed hash-checked tmux files to $destination."
Write-Host 'Requesting a Cof-Ai tmux session through Git Bash...'
Push-Location -LiteralPath $root
try {
    & $gitBash 'scripts/cof-ai-tmux.sh'
    if ($LASTEXITCODE -ne 0) { throw 'The local files were installed, but tmux could not start. See the error above.' }
} finally {
    Pop-Location
}
Write-Host 'The session launch was requested; actual attachment and compatibility still need verification.'
