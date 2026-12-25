@echo off
setlocal EnableExtensions
title Mock Activation API (TEST ONLY)
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Run start_bot.bat once first, so the environment is installed.
    pause
    exit /b 1
)

echo Starting the local MOCK activation API (simulated responses only).
echo Keep this window open while testing the bot with APP_ENV=staging.
echo.
".venv\Scripts\python.exe" scripts\mock_api_server.py
echo.
pause
