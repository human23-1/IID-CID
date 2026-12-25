@echo off
setlocal EnableExtensions
title IID-CID Telegram Bot
chcp 65001 >nul
cd /d "%~dp0"

echo ============================================================
echo   IID - CID Telegram Bot
echo ============================================================
echo.

rem ---------------------------------------------------------------
rem 1. Find Python 3.10+
rem ---------------------------------------------------------------
set "PY="
py -3.12 --version >nul 2>&1 && set "PY=py -3.12"
if not defined PY py -3 --version >nul 2>&1 && set "PY=py -3"
if not defined PY python --version >nul 2>&1 && set "PY=python"
if not defined PY (
    echo [ERROR] Python was not found.
    echo         Install Python 3.12 from https://www.python.org/downloads/
    echo         and tick "Add python.exe to PATH" during installation.
    goto :fail
)

rem ---------------------------------------------------------------
rem 2. Create the virtual environment (first run only)
rem ---------------------------------------------------------------
if not exist ".venv\Scripts\python.exe" (
    echo [SETUP] Creating virtual environment...
    %PY% -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Could not create the virtual environment.
        goto :fail
    )
)
set "VPY=%~dp0.venv\Scripts\python.exe"

rem ---------------------------------------------------------------
rem 3. Install / update dependencies when requirements.txt changes
rem ---------------------------------------------------------------
set "NEED_INSTALL=1"
if exist ".venv\requirements.installed" (
    fc /b "requirements.txt" ".venv\requirements.installed" >nul 2>&1 && set "NEED_INSTALL=0"
)
if "%NEED_INSTALL%"=="1" (
    echo [SETUP] Installing dependencies, please wait...
    "%VPY%" -m pip install --disable-pip-version-check -q -r requirements.txt
    if errorlevel 1 (
        echo [ERROR] Failed to install dependencies. Check your internet connection.
        goto :fail
    )
    copy /y "requirements.txt" ".venv\requirements.installed" >nul
)

rem ---------------------------------------------------------------
rem 4. Configuration file
rem ---------------------------------------------------------------
if not exist ".env" (
    copy /y ".env.example" ".env" >nul
    echo [SETUP] A new configuration file was created: .env
    echo.
    echo         Fill in at least:
    echo           TELEGRAM_BOT_TOKEN = token from @BotFather
    echo           ADMIN_IDS          = your Telegram numeric ID
    echo           HASH_SECRET        = any long random text, 32+ characters
    echo.
    echo         Notepad will open now. Save the file, close it,
    echo         and double-click start_bot.bat again.
    start "" notepad ".env"
    goto :fail
)

rem ---------------------------------------------------------------
rem 5. Optional: use Tesseract OCR if installed in the default folder
rem ---------------------------------------------------------------
if not defined TESSERACT_CMD (
    if exist "%ProgramFiles%\Tesseract-OCR\tesseract.exe" set "TESSERACT_CMD=%ProgramFiles%\Tesseract-OCR\tesseract.exe"
)

rem ---------------------------------------------------------------
rem 6. Run the bot (restarts automatically after an unexpected crash)
rem ---------------------------------------------------------------
:run
echo.
echo [START] Bot is starting. Keep this window open.
echo         To stop the bot: press Ctrl+C, or close this window.
echo.
"%VPY%" main.py
set "CODE=%ERRORLEVEL%"

if "%CODE%"=="0" (
    echo.
    echo [STOP] Bot stopped.
    goto :end
)
if "%CODE%"=="1" (
    echo.
    echo [ERROR] Bot could not connect. Check TELEGRAM_BOT_TOKEN in .env
    echo         and your internet connection. See the message above.
    goto :fail
)
if "%CODE%"=="2" (
    echo.
    echo [ERROR] Configuration problem in .env. See the message above.
    goto :fail
)
echo.
echo [WARN] Bot exited unexpectedly (code %CODE%). Restarting in 10 seconds...
echo        Close this window to cancel.
timeout /t 10 /nobreak >nul
goto :run

:fail
echo.
pause
exit /b 1

:end
pause
exit /b 0
