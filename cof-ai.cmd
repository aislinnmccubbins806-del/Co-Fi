@echo off
setlocal DisableDelayedExpansion
set "COFAI_WORKSPACE=%CD%"
set "COFAI_EXTRA="
set "COFAI_HAS_WORKSPACE="
:arguments
if "%~1"=="" goto launch
if /I "%~1"=="--help" goto help
if /I "%~1"=="-h" goto help
if /I "%~1"=="/?" goto help
if /I "%~1"=="--game" goto game_option
if /I "%~1"=="--workspace" goto workspace_option
set "COFAI_ARG=%~1"
if "%COFAI_ARG:~0,1%"=="-" goto invalid_arguments
if defined COFAI_HAS_WORKSPACE goto invalid_arguments
set "COFAI_WORKSPACE=%~1"
set "COFAI_HAS_WORKSPACE=1"
shift /1
goto arguments
:workspace_option
if defined COFAI_HAS_WORKSPACE goto invalid_arguments
shift /1
if "%~1"=="" goto invalid_arguments
set "COFAI_ARG=%~1"
if "%COFAI_ARG:~0,1%"=="-" goto invalid_arguments
set "COFAI_WORKSPACE=%~1"
set "COFAI_HAS_WORKSPACE=1"
shift /1
goto arguments
:game_option
if defined COFAI_EXTRA goto invalid_arguments
set "COFAI_EXTRA=--game"
shift /1
goto arguments
:launch
rem Resolve relative workspace paths before changing to the installation folder.
for %%I in ("%COFAI_WORKSPACE%") do set "COFAI_WORKSPACE=%%~fI"
if not exist "%COFAI_WORKSPACE%\." (
  echo Cof-Ai workspace must be an existing directory. 1>&2
  exit /b 2
)
pushd "%~dp0"
if errorlevel 1 exit /b 2
set "COFAI_PYTHON=python"
if exist "%~dp0.venv\Scripts\python.exe" set "COFAI_PYTHON=%~dp0.venv\Scripts\python.exe"
if "%COFAI_EXTRA%"=="--game" (
  "%COFAI_PYTHON%" -m game.custom_engine.main --workspace "%COFAI_WORKSPACE%"
) else (
  set "PYTHONPATH=%~dp0agent-cli\src;%PYTHONPATH%"
  "%COFAI_PYTHON%" -m companion_cli.hub.terminal --workspace "%COFAI_WORKSPACE%"
)
set "RESULT=%ERRORLEVEL%"
popd
exit /b %RESULT%
:invalid_arguments
echo Invalid Cof-Ai arguments. Use cof-ai --help. 1>&2
exit /b 2
:help
echo Usage: cof-ai [--workspace PATH] [--game]
echo        cof-ai [PATH] [--game]
echo.
echo Starts the terminal hub in the current directory by default.
echo --workspace PATH  Select an existing project directory.
echo --game            Start the local game instead of the hub.
echo --help, -h, /?    Show this help without starting a session.
echo.
echo Inside the hub: /caffie, /New Agent, /agent, /help
exit /b 0
