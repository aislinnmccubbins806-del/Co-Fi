@echo off
setlocal
for %%I in ("%~dp0..") do set "PROJECT_ROOT=%%~fI"
if not exist "%PROJECT_ROOT%\.venv\Scripts\python.exe" py -m venv "%PROJECT_ROOT%\.venv"
if errorlevel 1 exit /b 1
"%PROJECT_ROOT%\.venv\Scripts\python.exe" -m pip install -e "%PROJECT_ROOT%\agent-cli[test]"
exit /b %ERRORLEVEL%

