@echo off
setlocal
for %%I in ("%~dp0..") do set "PROJECT_ROOT=%%~fI"
if not exist "%PROJECT_ROOT%\.venv\Scripts\python.exe" (
  echo Run scripts\setup.cmd first.
  exit /b 1
)
set "TEST_PYTHON=%PROJECT_ROOT%\.venv\Scripts\python.exe"
"%TEST_PYTHON%" -c "import jsonschema" >nul 2>nul
if not errorlevel 1 goto test_ready
for /f "delims=" %%S in ('python -c "import site; print(site.getusersitepackages())"') do set "USER_SITE=%%S"
set "PYTHONPATH=%USER_SITE%;%PYTHONPATH%"
set "TEST_PYTHON=python"
:test_ready
set "PYTHONPATH=%PROJECT_ROOT%\agent-cli\src;%PYTHONPATH%"
if not defined COFAI_RUST_BACKEND_TEST if exist "%PROJECT_ROOT%\.tools\cofai-rust-target\release\cofai-command-core.exe" set "COFAI_RUST_BACKEND_TEST=%PROJECT_ROOT%\.tools\cofai-rust-target\release\cofai-command-core.exe"
if not defined COFAI_RUST_PROVIDER_TEST if exist "%PROJECT_ROOT%\.tools\cofai-rust-target\release\cofai-provider-service.exe" set "COFAI_RUST_PROVIDER_TEST=%PROJECT_ROOT%\.tools\cofai-rust-target\release\cofai-provider-service.exe"
if not defined COFAI_PIXEL_ART_TEST if exist "%PROJECT_ROOT%\.tools\cofai-rust-target\release\cofai-pixel-art.exe" set "COFAI_PIXEL_ART_TEST=%PROJECT_ROOT%\.tools\cofai-rust-target\release\cofai-pixel-art.exe"
if defined COFAI_RUST_BACKEND_TEST (
  echo Rust backend integration tests enabled.
) else (
  echo Rust backend not configured; backend integration tests will be skipped.
)
if defined COFAI_RUST_PROVIDER_TEST (
  echo Rust provider-service integration tests enabled.
) else (
  echo Rust provider service not configured; service integration tests will be skipped.
)
if defined COFAI_PIXEL_ART_TEST (
  echo Rust pixel-art integration tests enabled.
) else (
  echo Rust pixel-art adapter not configured; adapter integration tests will be skipped.
)
if defined COFAI_OPENCODE_TEST (
  echo Installed OpenCode startup tests enabled; they use an isolated profile and send no model prompt.
) else (
  echo Installed OpenCode startup tests skipped; set COFAI_OPENCODE_TEST to opt in.
)
pushd "%PROJECT_ROOT%"
"%TEST_PYTHON%" -m unittest discover -s agent-cli/tests -v
if errorlevel 1 (popd & exit /b 1)
"%TEST_PYTHON%" -m unittest discover -s agent-cli/tests -v
set "RESULT=%ERRORLEVEL%"
popd
exit /b %RESULT%

