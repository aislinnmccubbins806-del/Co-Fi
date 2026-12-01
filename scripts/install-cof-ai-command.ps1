# Adds a tiny `cof-ai` shim to the current user's PATH. Run once from the
# repository root; open a new terminal afterwards.
param([switch]$SkipPathUpdate)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$bin = Join-Path $env:LOCALAPPDATA 'CofAi\bin'
New-Item -ItemType Directory -Force -Path $bin | Out-Null
$launcher = Join-Path $bin 'cof-ai.cmd'
$helper = Join-Path $bin 'cof-ai-launch.ps1'
# The batch file is ASCII and never contains the raw installation path.
# Decode it in PowerShell so cmd.exe cannot reinterpret characters in the path.
$encodedRoot = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($root))
$helperContent = @'
param(
    [Parameter(Mandatory = $true, Position = 0)][string]$EncodedRoot,
    [Parameter(ValueFromRemainingArguments = $true)][string[]]$LauncherArgs
)
$ErrorActionPreference = 'Stop'
$root = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($EncodedRoot))
& (Join-Path $root 'cof-ai.cmd') @LauncherArgs
exit $LASTEXITCODE
'@
[IO.File]::WriteAllText($helper, $helperContent, [Text.Encoding]::ASCII)
$content = "@echo off`r`nsetlocal DisableDelayedExpansion`r`npowershell.exe -NoProfile -ExecutionPolicy Bypass -File `"%~dp0cof-ai-launch.ps1`" $encodedRoot %*`r`nexit /b %ERRORLEVEL%`r`n"
[IO.File]::WriteAllText($launcher, $content, [Text.Encoding]::ASCII)
if ($SkipPathUpdate) {
    Write-Host "Installed cof-ai launcher at $launcher without changing PATH."
    exit 0
}
$userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
if (($userPath -split ';') -notcontains $bin) {
    $updatedPath = if ([string]::IsNullOrWhiteSpace($userPath)) { $bin } else { $userPath.TrimEnd(';') + ";$bin" }
    [Environment]::SetEnvironmentVariable('Path', $updatedPath, 'User')
}
Write-Host "Installed cof-ai. Open a new PowerShell window, then run: cof-ai"
