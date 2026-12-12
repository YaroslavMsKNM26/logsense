@echo off
rem LogSense launcher for Windows: creates .venv, installs requirements, starts the server.
cd /d "%~dp0"

where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")

if not exist ".venv\Scripts\activate.bat" (
    echo Creating virtual environment...
    %PY% -m venv .venv || (echo Python not found. Install Python 3.9+ from python.org and tick "Add python.exe to PATH". & pause & exit /b 1)
)
call .venv\Scripts\activate.bat

echo Installing dependencies (first run takes 1-3 min)...
python -m pip install -q --upgrade pip
python -m pip install -q -r requirements.txt || (echo Failed to install dependencies. Check the internet connection. & pause & exit /b 1)

echo.
echo Open in browser: http://127.0.0.1:8000
start "" cmd /c "timeout /t 4 >nul & start http://127.0.0.1:8000"
python -m uvicorn app.api.main:app --host 127.0.0.1 --port 8000
pause
