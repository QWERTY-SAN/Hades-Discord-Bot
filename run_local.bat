@echo off
setlocal
cd /d "%~dp0"

rem Prefer the repository's pinned Python version; allow a Python 3.11+ command fallback.
set "PY_CMD="
py -3.11 --version >nul 2>&1
if not errorlevel 1 set "PY_CMD=py -3.11"

if not defined PY_CMD (
    python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
    if not errorlevel 1 set "PY_CMD=python"
)

if not defined PY_CMD (
    echo ERROR: Python 3.11 or newer was not found.
    echo Install Python 3.11 from https://www.python.org/downloads/windows/
    echo Make sure the Python launcher or python.exe is added to PATH.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo Creating the local virtual environment...
    %PY_CMD% -m venv .venv
    if errorlevel 1 goto setup_failed
)

set "VENV_PYTHON=%CD%\.venv\Scripts\python.exe"

echo Installing or checking project dependencies...
"%VENV_PYTHON%" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto setup_failed

if not exist ".env" (
    copy /Y ".env.example" ".env" >nul
    if errorlevel 1 goto setup_failed
    echo Created .env from .env.example.
    start "" notepad "%CD%\.env"
    echo Add your Discord, Gemini, and Groq keys in Notepad, save the file,
    echo then return here and press a key.
    pause >nul
)

:check_secrets
"%VENV_PYTHON%" -c "from dotenv import dotenv_values; import sys; keys=('DISCORD_TOKEN','GEMINI_API_KEY','GROQ_API_KEY'); values=dotenv_values('.env'); missing=[key for key in keys if not values.get(key) or values[key].strip().lower().startswith(('your_', 'replace_me', 'placeholder_')) or values[key].strip().lower() in ('changeme', 'change_me', 'paste_key_here')]; print('Missing or placeholder values: ' + ', '.join(missing) if missing else 'Required local credentials are configured.'); sys.exit(1 if missing else 0)"
if errorlevel 1 (
    echo Please add all three real credentials to .env. The file will open again.
    start "" notepad "%CD%\.env"
    pause >nul
    goto check_secrets
)

echo.
echo Starting Hades Discord Bot...
echo Dashboard: http://127.0.0.1:10000/
echo Press Ctrl+C to stop.
echo.
"%VENV_PYTHON%" main.py
set "BOT_EXIT_CODE=%ERRORLEVEL%"
echo.
echo Hades Discord Bot has stopped.
pause
exit /b %BOT_EXIT_CODE%

:setup_failed
echo.
echo ERROR: Local setup failed. Check the message above and try again.
pause
exit /b 1
