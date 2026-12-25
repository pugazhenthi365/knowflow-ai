@echo off
rem Double-click to set up and start KnowFlow AI. See scripts\start_local.py.
setlocal
title KnowFlow AI
cd /d "%~dp0"

where uv >nul 2>nul
if errorlevel 1 (
  echo PROBLEM: uv is not installed. See https://docs.astral.sh/uv/
  goto failed
)
where npm >nul 2>nul
if errorlevel 1 (
  echo PROBLEM: Node.js is not installed. Install version 22 from https://nodejs.org
  goto failed
)

echo Checking the installed packages...
uv sync --all-packages --quiet
if errorlevel 1 goto failed
rem Quick when nothing changed; installs what an update of the project added.
call npm install --no-audit --no-fund --prefer-offline --loglevel=error
if errorlevel 1 goto failed

uv run --no-sync python scripts\start_local.py
if errorlevel 1 goto failed
exit /b 0

:failed
echo.
echo KnowFlow AI did not start. Copy the text above and send it to get help.
pause
exit /b 1
