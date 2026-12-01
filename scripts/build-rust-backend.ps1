# Build the local Rust agent backend without changing the user's PATH.
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
if (-not (Get-Command cargo -ErrorAction SilentlyContinue)) {
    throw 'Rust cargo was not found. Install the Rust toolchain before building the backend.'
}
$env:CARGO_TARGET_DIR = Join-Path $root '.tools\cofai-rust-target'
$manifest = Join-Path $root 'agent-cli\rust-command-core\Cargo.toml'
Write-Host 'Building the Cof-Ai Rust backend. Cargo may download missing locked dependencies.'
& cargo build --locked --release --manifest-path $manifest
if ($LASTEXITCODE -ne 0) { throw 'Rust backend build failed.' }
Write-Host "Backend built at $env:CARGO_TARGET_DIR\release\cofai-command-core.exe"
Write-Host "Experimental provider service built at $env:CARGO_TARGET_DIR\release\cofai-provider-service.exe"
Write-Host "Pixel-art adapter built at $env:CARGO_TARGET_DIR\release\cofai-pixel-art.exe"
Write-Host "Image input packager built at $env:CARGO_TARGET_DIR\release\cofai-image.exe"
Write-Host "Agent-tool MCP proxy built at $env:CARGO_TARGET_DIR\release\cofai-agent-tool-mcp.exe"
Write-Host "Native Craft service built at $env:CARGO_TARGET_DIR\release\cofai-craft-service.exe"
Write-Host "YouTube service built at $env:CARGO_TARGET_DIR\release\cofai-youtube-service.exe"
